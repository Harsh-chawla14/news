"""Saare news sources yahan hain. Naya source add karna ho to bas ek line jodo.

kind = "rss"   -> direct RSS feed
kind = "gnews" -> Google News RSS (jis site ka direct RSS nahi / toot jata hai)
Koi feed band ho jaye to bot crash nahi hota, bas skip karta hai.
Check karne ke liye:  python newsbot.py --check-feeds
"""


def gn(site, hindi=False):
    if hindi:
        tail = "hl=hi&gl=IN&ceid=IN:hi"
    else:
        tail = "hl=en-IN&gl=IN&ceid=IN:en"
    return f"https://news.google.com/rss/search?q=site:{site}+when:1d&{tail}"


FEEDS = [
    # ---------- Indian English ----------
    ("NDTV", "https://feeds.feedburner.com/ndtvnews-top-stories", "rss"),
    ("NDTV", "https://feeds.feedburner.com/ndtvnews-latest", "rss"),
    ("NDTV", "https://feeds.feedburner.com/ndtvnews-india-news", "rss"),
    ("Times of India", "https://timesofindia.indiatimes.com/rssfeedstopstories.cms", "rss"),
    ("Times of India", "https://timesofindia.indiatimes.com/rssfeeds/-2128936835.cms", "rss"),
    ("Times of India", "https://timesofindia.indiatimes.com/rssfeedmostrecent.cms", "rss"),
    ("Indian Express", "https://indianexpress.com/feed/", "rss"),
    ("Indian Express", "https://indianexpress.com/section/india/feed/", "rss"),
    ("Indian Express", "https://indianexpress.com/section/political-pulse/feed/", "rss"),
    ("Hindustan Times", "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml", "rss"),
    ("Hindustan Times", "https://www.hindustantimes.com/feeds/rss/trending/rssfeed.xml", "rss"),
    ("India Today", gn("indiatoday.in"), "gnews"),
    ("News18", "https://www.news18.com/commonfeeds/v1/eng/rss/india.xml", "rss"),
    ("Firstpost", "https://www.firstpost.com/commonfeeds/v1/mfp/rss/india.xml", "rss"),
    ("The Hindu", "https://www.thehindu.com/news/national/feeder/default.rss", "rss"),
    ("The Print", "https://theprint.in/feed/", "rss"),
    ("Scroll", "https://feeds.feedburner.com/ScrollinArticles.rss", "rss"),
    ("The Wire", "https://thewire.in/feed", "rss"),
    ("Newslaundry", "https://www.newslaundry.com/feed", "rss"),
    ("The Quint", "https://www.thequint.com/stories.rss", "rss"),

    # ---------- Hindi ----------
    ("Aaj Tak", gn("aajtak.in", hindi=True), "gnews"),
    ("ABP Live", "https://www.abplive.com/home/feed", "rss"),
    ("ABP Live", "https://www.abplive.com/trending/feed", "rss"),
    ("ABP Live", gn("abplive.com", hindi=True), "gnews"),
    ("NDTV Hindi", "https://khabar.ndtv.com/rss", "rss"),
    ("Dainik Bhaskar", gn("bhaskar.com", hindi=True), "gnews"),
    ("Amar Ujala", gn("amarujala.com", hindi=True), "gnews"),
    ("Live Hindustan", gn("livehindustan.com", hindi=True), "gnews"),
    ("Dainik Jagran", gn("jagran.com", hindi=True), "gnews"),

    # ---------- International ----------
    ("Reuters", gn("reuters.com"), "gnews"),
    ("BBC News", "http://feeds.bbci.co.uk/news/world/asia/india/rss.xml", "rss"),
    ("BBC News", "http://feeds.bbci.co.uk/news/world/rss.xml", "rss"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml", "rss"),
    ("The Guardian", "https://www.theguardian.com/world/india/rss", "rss"),
    ("The Guardian", "https://www.theguardian.com/world/rss", "rss"),

    # ---------- Business (sirf conflict/scam wali khabar filter se nikalegi) ----------
    ("Economic Times", "https://economictimes.indiatimes.com/news/politics-and-nation/rssfeeds/1052732854.cms", "rss"),
    ("Economic Times", "https://economictimes.indiatimes.com/news/india/rssfeeds/81582957.cms", "rss"),
    ("Mint", "https://www.livemint.com/rss/news", "rss"),
    ("Business Standard", "https://www.business-standard.com/rss/home_page_top_stories.rss", "rss"),
    ("Moneycontrol", "https://www.moneycontrol.com/rss/latestnews.xml", "rss"),

    # ---------- Government / regulators ----------
    ("PIB", "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3", "rss"),
    ("RBI", "https://rbi.org.in/pressreleases_rss.xml", "rss"),
    ("SEBI", "https://www.sebi.gov.in/sebirss.xml", "rss"),
]
