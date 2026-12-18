#!/usr/bin/env python3
"""
News Alert Bot
RSS feeds -> dedupe -> keyword filter -> AI (relevance + Hinglish summary) -> Telegram

Usage:
  python newsbot.py --test            # Telegram pe test message
  python newsbot.py --check-feeds     # har feed chal rahi hai ya nahi
  python newsbot.py --dry             # Telegram bheje bina console pe dikhao
  python newsbot.py                   # ek baar chalao (GitHub Actions ke liye)
  python newsbot.py --loop            # hamesha chalao (VM/laptop ke liye)
"""
import argparse
import calendar
import csv
import hashlib
import html
import json
import logging
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import feedparser
import requests

from feeds import FEEDS

try:
    import trafilatura
except ImportError:  # pragma: no cover
    trafilatura = None
try:
    from googlenewsdecoder import gnewsdecoder
except ImportError:  # pragma: no cover
    gnewsdecoder = None

# ----------------------------------------------------------------- config
BASE = Path(__file__).parent
STATE_DIR = BASE / "state"
STATE_DIR.mkdir(exist_ok=True)
STATE_FILE = STATE_DIR / "state.json"
CSV_FILE = STATE_DIR / "articles.csv"


def env_int(name, default):
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


TG_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TG_CHAT = os.getenv("TELEGRAM_CHAT_ID", "").strip()
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip() or "gemini-2.5-flash-lite"

MAX_AGE_H = env_int("MAX_AGE_HOURS", 6)         # isse purani khabar ignore
MAX_AI_PER_RUN = env_int("MAX_AI_PER_RUN", 8)   # free limit bachane ke liye
AI_DELAY = env_int("AI_DELAY_SECONDS", 5)       # free tier RPM limit (~15/min) ke andar rehne ke liye
MAX_SEND_PER_RUN = env_int("MAX_SEND_PER_RUN", 25)
POLL_SECONDS = env_int("POLL_SECONDS", 300)     # sirf --loop mode me
SIMILARITY = 0.55                               # same story pehchanne ka threshold

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8",
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                    datefmt="%H:%M:%S")
log = logging.getLogger("newsbot")

# ----------------------------------------------------------------- filters
# Pure market / rate wali khabar -> drop (jab tak koi conflict word na ho)
MARKET_BLOCK = re.compile(
    r"sensex|nifty|bank nifty|stock market|share market|stocks? to (buy|watch)|"
    r"share price|target price|buy rating|gold (rate|price)|silver (rate|price)|"
    r"\bipo\b|\bgmp\b|mutual fund|\bsip\b|rupee (opens|closes|falls|rises|settles|gains)|"
    r"dollar vs rupee|bitcoin|crypto|dividend|stock split|quarterly results|"
    r"q[1-4] ?(fy ?\d+)? results|net profit|market cap|"
    r"सेंसेक्स|निफ्टी|शेयर बाजार|शेयर बाज़ार|सोने का भाव|सोने के दाम|चांदी|आईपीओ|"
    r"सोना.{0,10}(भाव|दाम|कीमत)", re.I)

# In words ke hote hue business khabar bhi rakho (jhagda / scam / jaanch)
CONFLICT_KEEP = re.compile(
    r"fraud|scam|probe|raid|arrest|\bED\b|\bCBI\b|hindenburg|feud|fight|battle|dispute|"
    r"clash|lawsuit|sues?\b|allegation|crackdown|protest|layoff|boycott|takeover|"
    r"insider trading|manipulation|default|bankruptcy|"
    r"घोटाला|छापा|जांच|विवाद|गिरफ्तार|आरोप|लड़ाई|झगड़ा|धोखाधड़ी", re.I)

STOP = {"the", "and", "for", "with", "from", "that", "this", "after", "over", "into",
        "says", "said", "will", "has", "have", "are", "was", "his", "her", "new",
        "india", "indian", "के", "की", "का", "में", "से", "को", "ने", "पर", "है", "और"}


def clean(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def is_noise(title, summary):
    blob = f"{title} {summary}"
    return bool(MARKET_BLOCK.search(blob)) and not CONFLICT_KEEP.search(blob)


def tokens(title):
    words = re.findall(r"[a-z0-9\u0900-\u097f]+", title.lower())
    return {w for w in words if len(w) > 2 and w not in STOP}


def jaccard(a, b):
    return len(a & b) / len(a | b) if a and b else 0.0


# ----------------------------------------------------------------- state
def load_state():
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception as e:
            log.warning("state file corrupt (%s), fresh start", e)
    return {"initialized": False, "seen": {}, "recent": []}


def save_state(state):
    now = time.time()
    state["seen"] = {k: v for k, v in state["seen"].items() if now - v < 5 * 86400}
    state["recent"] = [r for r in state["recent"] if now - r["ts"] < 36 * 3600]
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE_FILE)


def log_csv(row):
    new = not CSV_FILE.exists()
    with CSV_FILE.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time_utc", "source", "category", "headline", "url", "cluster"])
        w.writerow(row)


# ----------------------------------------------------------------- fetching
def entry_ts(e):
    t = e.get("published_parsed") or e.get("updated_parsed")
    return calendar.timegm(t) if t else None


def fetch_feed(feed):
    name, url, kind = feed
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        r.raise_for_status()
        parsed = feedparser.parse(r.content)
        items = []
        for e in parsed.entries:
            title = clean(e.get("title"))
            link = (e.get("link") or "").strip()
            if not title or not link:
                continue
            source = name
            if kind == "gnews":
                src = e.get("source")
                if src and src.get("title"):
                    source = clean(src["title"])
                if " - " in title:
                    title = title.rsplit(" - ", 1)[0].strip()
                key_src = e.get("id") or link
            else:
                key_src = re.sub(r"[?&]utm_[^&]+", "", link.split("#")[0])
            items.append({
                "source": source, "title": title, "url": link,
                "summary": clean(e.get("summary") or e.get("description")),
                "ts": entry_ts(e),
                "key": hashlib.sha1(key_src.encode()).hexdigest()[:16],
            })
        return name, url, items, None
    except Exception as ex:
        return name, url, [], f"{type(ex).__name__}: {str(ex)[:80]}"


def fetch_all():
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(fetch_feed, FEEDS))
    items, bad = [], 0
    for name, url, got, err in results:
        if err:
            bad += 1
            log.warning("FEED FAIL %-16s %s", name, err)
        items.extend(got)
    log.info("feeds ok=%d fail=%d items=%d", len(results) - bad, bad, len(items))
    return items


def resolve_url(url):
    if "news.google.com" in url and gnewsdecoder:
        try:
            res = gnewsdecoder(url, interval=1)
            if res.get("status"):
                return res["decoded_url"]
        except Exception:
            pass
    return url


def get_text(url):
    if trafilatura is None or "news.google.com" in url:
        return ""
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        if r.ok:
            return (trafilatura.extract(r.text) or "")[:5000]
    except Exception:
        pass
    return ""


# ----------------------------------------------------------------- AI
PROMPT = """You are a news desk assistant for an Indian YouTube creator who makes videos on
politics, social issues, public awareness, viral/trending stories, crime, governance, courts,
environment, health, education, jobs, geopolitics and big-business conflicts.

Decide if this article is useful for him. relevant=false ONLY for: pure market/price updates
(sensex, nifty, gold/silver rates, stock tips, IPO, earnings) with no conflict, routine product
launches/deals/ads/shopping lists, horoscope. Everything else is relevant=true.

Reply with ONLY a JSON object:
{{"relevant": true/false,
  "category": one of "politics","social","viral","crime","world","business_conflict","other",
  "headline": "short headline in Hinglish (Roman script)",
  "points": ["4-5 key points in simple Hinglish (Roman script), each under 200 characters,
              keep exact numbers, names, places"]}}

SOURCE: {source}
TITLE: {title}
TEXT: {text}"""


def ai_analyze(item, text):
    body = {
        "contents": [{"parts": [{"text": PROMPT.format(
            source=item["source"], title=item["title"],
            text=text or item["summary"] or item["title"])}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    for attempt in range(2):
        try:
            r = requests.post(url, json=body, timeout=45,
                              headers={"x-goog-api-key": GEMINI_KEY,
                                       "Content-Type": "application/json"})
            if r.status_code == 429 and attempt == 0:
                time.sleep(8)
                continue
            r.raise_for_status()
            raw = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
            data = json.loads(raw)
            if isinstance(data, list) and data:
                data = data[0]
            return data if isinstance(data, dict) else None
        except Exception as e:
            log.warning("AI fail (%s): %s", item["source"], str(e)[:100])
            return None
    return None


def fallback_points(summary):
    if not summary:
        return []
    sents = re.split(r"(?<=[.!?।])\s+", summary)
    return [s[:200] for s in sents[:3] if len(s) > 20]


# ----------------------------------------------------------------- telegram
def tg_send(text):
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    payload = {"chat_id": TG_CHAT, "text": text[:4000], "parse_mode": "HTML"}
    for attempt in range(2):
        try:
            r = requests.post(url, json=payload, timeout=20)
            if r.status_code == 429 and attempt == 0:
                time.sleep(int(r.json().get("parameters", {}).get("retry_after", 5)) + 1)
                continue
            if not r.ok:
                log.error("Telegram error %s: %s", r.status_code, r.text[:200])
            return r.ok
        except Exception as e:
            log.error("Telegram exception: %s", e)
            return False
    return False


def format_msg(item, url, category, headline, points, others):
    esc = html.escape
    lines = [f"📰 <b>{esc(item['source'])}</b>  #{esc(category or 'news')}",
             f"<b>{esc(headline)}</b>", ""]
    lines += [f"• {esc(p[:220])}" for p in points[:5]]
    if others:
        lines += ["", "🔥 Aur bhi cover kar rahe: " + esc(", ".join(others[:5]))]
    lines += ["", f"🔗 {esc(url)}"]
    return "\n".join(lines)


# ----------------------------------------------------------------- main run
def run_once(dry=False):
    state = load_state()
    now = time.time()
    first_run = not state.get("initialized")

    fresh = {}
    for it in fetch_all():
        if it["key"] in state["seen"] or it["key"] in fresh:
            continue
        if it["ts"] and now - it["ts"] > MAX_AGE_H * 3600:
            state["seen"][it["key"]] = now
            continue
        fresh[it["key"]] = it
    items = sorted(fresh.values(), key=lambda x: x["ts"] or now)

    if first_run:
        for it in items:
            state["seen"][it["key"]] = now
            state["recent"].append({"id": it["key"], "tok": sorted(tokens(it["title"])),
                                    "ts": now, "outlets": [it["source"]]})
        state["initialized"] = True
        if not dry:
            save_state(state)
            tg_send("✅ News bot chalu ho gaya. Ab se sirf nayi khabar aayegi.")
        log.info("first run: %d existing articles seeded silently", len(items))
        return

    sent = ai_used = fails = ai_fails = 0
    for it in items:
        if sent >= MAX_SEND_PER_RUN or fails >= 3:
            break  # bachi hui khabar agle run me (unseen rahegi)
        key = it["key"]

        if is_noise(it["title"], it["summary"]):
            state["seen"][key] = now
            continue

        tok = tokens(it["title"])
        dup = next((r for r in state["recent"] if jaccard(tok, set(r["tok"])) >= SIMILARITY), None)
        if dup:  # same story pehle bhej chuke
            if it["source"] not in dup["outlets"]:
                dup["outlets"].append(it["source"])
            log_csv([time.strftime("%Y-%m-%d %H:%M", time.gmtime(now)), it["source"], "dup",
                     it["title"], it["url"], dup["id"]])
            state["seen"][key] = now
            continue

        url = resolve_url(it["url"])
        info = None
        if GEMINI_KEY and ai_used < MAX_AI_PER_RUN and ai_fails < 2:
            info = ai_analyze(it, get_text(url))
            ai_used += 1
            if info is None:
                ai_fails += 1  # quota khatam ho to is run me AI band
            time.sleep(AI_DELAY)  # free-tier rate limit se bachne ke liye
        if info and info.get("relevant") is False:
            state["seen"][key] = now
            continue

        headline = (info or {}).get("headline") or it["title"]
        points = (info or {}).get("points") or fallback_points(it["summary"])
        points = [str(p) for p in points if p]
        category = (info or {}).get("category") or "news"
        msg = format_msg(it, url, category, headline, points, [])

        if dry:
            print("\n" + msg + "\n" + "-" * 40)
            ok = True
        else:
            ok = tg_send(msg)
            time.sleep(1)
        if ok:
            sent += 1
            fails = 0
            state["seen"][key] = now
            state["recent"].append({"id": key, "tok": sorted(tok), "ts": now,
                                    "outlets": [it["source"]]})
            log_csv([time.strftime("%Y-%m-%d %H:%M", time.gmtime(now)), it["source"],
                     category, headline, url, key])
        else:
            fails += 1

    log.info("new=%d sent=%d ai_calls=%d", len(items), sent, ai_used)
    if not dry:
        save_state(state)


def check_feeds():
    with ThreadPoolExecutor(max_workers=8) as pool:
        for name, url, got, err in pool.map(fetch_feed, FEEDS):
            status = f"OK   {len(got):3d} items" if not err else f"FAIL {err}"
            print(f"{name:16s} {status}  {url[:70]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--check-feeds", action="store_true")
    args = ap.parse_args()

    if args.check_feeds:
        return check_feeds()
    if args.test:
        ok = tg_send("✅ Test message: Telegram connection sahi hai.")
        print("Telegram OK" if ok else "Telegram FAIL - token/chat id check karo")
        print("Gemini key:", "set" if GEMINI_KEY else "NOT set (bina AI summary ke chalega)")
        return
    if not args.dry and not (TG_TOKEN and TG_CHAT):
        sys.exit("TELEGRAM_BOT_TOKEN aur TELEGRAM_CHAT_ID set karo")

    if args.loop:
        while True:
            try:
                run_once(args.dry)
            except Exception:
                log.exception("run failed, retrying next cycle")
            time.sleep(POLL_SECONDS)
    else:
        run_once(args.dry)


if __name__ == "__main__":
    main()
