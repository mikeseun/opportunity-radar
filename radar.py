import os
import json
import xml.etree.ElementTree as ET
import urllib.request
import urllib.parse
import time
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]

SEEN_FILE = "seen_urls.json"

RSS_FEEDS = [
    ("Product Hunt AI", "https://www.producthunt.com/feed?category=artificial-intelligence"),
    ("Product Hunt SaaS", "https://www.producthunt.com/feed?category=saas"),
    ("Hacker News", "https://hnrss.org/newest?points=100"),
]


def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r") as f:
            return set(json.load(f))
    return set()


def save_seen(seen):
    with open(SEEN_FILE, "w") as f:
        json.dump(sorted(seen)[-1000:], f, indent=2)


def fetch_rss(source_name, url):
    items = []
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            root = ET.fromstring(resp.read())
        for entry in root.findall(".//item")[:15] + root.findall(
            ".//{http://www.w3.org/2005/Atom}entry"
        )[:15]:
            title = (
                entry.findtext("title")
                or entry.findtext("{http://www.w3.org/2005/Atom}title")
                or ""
            ).strip()
            link = entry.findtext("link")
            if not link:
                link_el = entry.find("{http://www.w3.org/2005/Atom}link")
                link = link_el.attrib.get("href", "") if link_el is not None else ""
            if title and link:
                items.append({"source": source_name, "title": title, "url": link.strip()})
    except Exception as e:
        print(f"Error fetching {source_name}: {e}")
    return items


def fetch_hn_show():
    items = []
    try:
        url = "https://hn.algolia.com/api/v1/search_by_date?tags=show_hn&numericFilters=points>20"
        with urllib.request.urlopen(url, timeout=20) as resp:
            data = json.loads(resp.read().decode())
        for hit in data.get("hits", [])[:20]:
            title = hit.get("title", "").strip()
            link = hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
            if title and link:
                items.append({"source": "HN Show", "title": title, "url": link})
    except Exception as e:
        print(f"Error fetching HN Show: {e}")
    return items


def ask_gemini(items):
    prompt = f"""You are a sharp market-intelligence analyst writing a daily "Opportunity Radar" brief for a solo digital operator (web/funnel design, marketing automation, AI workflows, content).

Review these newly discovered launches and discussions:
{json.dumps(items, indent=2)}

Ignore generic hype, crypto/trading noise, and academic news. Pick ONLY the top 3–5 concrete monetization opportunities (services people will pay to set up, digital products, or emerging niches).

Format cleanly for Telegram (under 3500 characters):
1. Start with a bold title: **Daily Opportunity Radar**
2. For each pick, include:
   - What the opportunity is
   - Why it matters / fastest way to test it for $100–$500
   - The source link
3. End with 1 short line on what noise to ignore today."""

    models = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode()

    last_error = None
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_API_KEY}"
        for attempt in range(3):
            try:
                req = urllib.request.Request(
                    url, data=payload, headers={"Content-Type": "application/json"}, method="POST"
                )
                with urllib.request.urlopen(req, timeout=90) as resp:
                    result = json.loads(resp.read().decode())
                return result["candidates"][0]["content"]["parts"][0]["text"]
            except Exception as e:
                last_error = e
                print(f"{model} attempt {attempt + 1} failed: {e}")
                time.sleep(5 * (attempt + 1))

    raise last_error


def send_telegram(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = urllib.parse.urlencode(
        {
            "chat_id": TELEGRAM_CHAT_ID,
            "text": text[:4000],
            "disable_web_page_preview": "true",
        }
    ).encode()
    req = urllib.request.Request(url, data=payload, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        print("Telegram status:", resp.status)


def main():
    seen = load_seen()
    raw_items = fetch_hn_show()
    for name, url in RSS_FEEDS:
        raw_items.extend(fetch_rss(name, url))

    new_items = []
    for item in raw_items:
        if item["url"] not in seen:
            new_items.append(item)
            seen.add(item["url"])

    if not new_items:
        print("No new items found.")
        return

    brief = ask_gemini(new_items[:25])
    send_telegram(brief)
    save_seen(seen)


if __name__ == "__main__":
    main()
