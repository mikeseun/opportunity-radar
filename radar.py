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
    ("Product Hunt", "https://www.producthunt.com/feed"),
    ("Indie Hackers", "https://www.indiehackers.com/feed.xml"),
    ("Hacker News Ask", "https://hnrss.org/ask?points=50"),
    ("Hacker News Jobs/Freelance", "https://hnrss.org/whoishiring/jobs"),
    ("We Work Remotely", "https://weworkremotely.com/remote-jobs.rss"),
    # --- Reddit via Google News RSS (bypasses Reddit 429 blocks) ---
    ("Reddit Gigs & Hustles", "https://news.google.com/rss/search?q=site:reddit.com/r/sidehustle+OR+site:reddit.com/r/Entrepreneur+OR+site:reddit.com/r/passive_income+when:2d&hl=en-US&gl=US&ceid=US:en"),
    ("Reddit Freelance & Hire", "https://news.google.com/rss/search?q=site:reddit.com/r/forhire+OR+site:reddit.com/r/slavelabour+OR+site:reddit.com/r/freelance+when:2d&hl=en-US&gl=US&ceid=US:en"),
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
        req = urllib.request.Request(
            url, headers={"User-Agent": "OpportunityRadarBot/1.0"}
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            xml_data = resp.read()
        root = ET.fromstring(xml_data)
        entries = root.findall(".//item") or root.findall(
            ".//{http://www.w3.org/2005/Atom}entry"
        )
        for entry in entries[:15]:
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
                clean_link = link.strip()
                if "news.google.com/rss/articles/" in clean_link:
                    clean_link = "https://www.google.com/search?q=" + urllib.parse.quote_plus(f"{title} site:reddit.com")
                items.append({"source": source_name, "title": title, "url": clean_link})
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
    prompt = f"""You are a practical business scout and outreach copywriter finding real, immediate MONEY-MAKING opportunities for a solo freelancer (web/funnel design, marketing automation, AI content/video, digital products).

Review these fresh listings and posts:
{json.dumps(items, indent=2)}

STRICT RULES:
- DO NOT report software updates, coding libraries, developer tools, or tech news.
- Explain everything in plain, simple English.
- Pick the top 4 concrete ways to actually make money from this list (paying client gigs, freelance requests, proven digital product niches, or service gaps people will pay for).
- For EVERY opportunity, write a short, natural, non-salesy message, email, or reply I can copy-paste and send immediately.
- Match the message format to the source (e.g., short DM/comment reply for Reddit or Product Hunt, crisp email pitch for job/business listings).

Format using clean Telegram HTML (<b>bold</b>, <code>copyable text</code>, and <a href="URL">Link</a> — NO markdown asterisks, keep total length under 3600 characters):
1. Start with: <b>💰 Daily Money-Making Radar</b>
2. For each opportunity, use this exact format:

<b>1. [Simple Name of the Opportunity]</b>
• <b>What it is:</b> 1 plain sentence explaining how it makes money.
• <b>Who pays & how much:</b> Realistic buyer + price range.
• <b>Ready-to-send reply/DM/email:</b>
<code>[Write a crisp, natural 2–4 sentence message I can copy and send directly. No fake placeholders like [Your Name]—keep it clean and ready to paste.]</code>
• <b>Source:</b> <a href="URL">View post</a>"""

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
            "parse_mode": "HTML",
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
