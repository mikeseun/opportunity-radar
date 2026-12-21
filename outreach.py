import html
import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

SEEN_FILE = "seen_outreach.json"

OFFER_PROFILE = """
Services & Proof:
- Sales Funnels, Landing Pages & Sales Pages: Systeme.io, WordPress (Elementor, Astra), Hostinger, HTML/CSS
- CRM & Email Automation: GoHighLevel, Mailchimp, Fillout, ManyChat, lead capture & follow-up flows
- Growth & Content Assets: SEO basics, conversion/UI cleanup, short-form video editing (CapCut), Canva Pro graphics, AI video/content workflows
- Portfolio: https://michaelpage.systeme.io/portfolio
- Style: Direct, practical, low-friction audit/loom or quick mockup offer (no spammy fluff).
"""

# Buying-signal feeds via Google News RSS (last 2 days)
OUTREACH_FEEDS = [
    (
        "Launch - Funnel/Landing Need",
        "https://news.google.com/rss/search?q=(%22launching+soon%22+OR+%22waitlist%22+OR+%22new+course%22+OR+%22webinar%22)+(funnel+OR+%22landing+page%22+OR+%22sales+page%22)+when:2d&hl=en-US&gl=US&ceid=US:en",
    ),
    (
        "CRM & Follow-Up Gaps",
        "https://news.google.com/rss/search?q=(GoHighLevel+OR+HubSpot+OR+Mailchimp+OR+CRM)+(automation+OR+%22lead+capture%22+OR+onboarding)+when:2d&hl=en-US&gl=US&ceid=US:en",
    ),
    (
        "WordPress & SEO Fixes",
        "https://news.google.com/rss/search?q=(WordPress+OR+Shopify)+(redesign+OR+%22site+speed%22+OR+SEO+OR+checkout)+when:2d&hl=en-US&gl=US&ceid=US:en",
    ),
    (
        "Creator & Brand Video/Design",
        "https://news.google.com/rss/search?q=(%22TikTok+Shop%22+OR+%22Reels%22+OR+%22YouTube+Shorts%22)+(creator+OR+UGC+OR+brand+kit)+when:2d&hl=en-US&gl=US&ceid=US:en",
    ),
]


def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r") as f:
            return set(json.load(f))
    return set()


def save_seen(seen):
    with open(SEEN_FILE, "w") as f:
        json.dump(list(seen)[-500:], f)


def fetch_rss(source_name, url):
    items = []
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "OutreachRadarBot/1.0"}
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            xml_data = resp.read()
        root = ET.fromstring(xml_data)
        entries = root.findall(".//item") or root.findall(
            ".//{http://www.w3.org/2005/Atom}entry"
        )
        for entry in entries[:6]:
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
                    q = urllib.parse.quote_plus(title)
                    clean_link = f"https://www.google.com/search?q={q}"
                items.append(
                    {"source": source_name, "title": title, "url": clean_link}
                )
    except Exception as e:
        print(f"Error fetching {source_name}: {e}")
    return items


def ask_gemini(signals):
    prompt = f"""You are a sharp B2B outreach strategist turning fresh market signals into warm, high-reply freelance pitches.

OFFER & PROOF:
{OFFER_PROFILE}

FRESH SIGNALS:
{json.dumps(signals, indent=2)}

TASK:
Pick the TOP 3 prospects/angles where a solo freelancer can pitch a concrete, low-risk deliverable this week.
For each one, output:
- Target & Angle (1 line)
- Pitchable Offer (1 line, e.g., funnel teardown + build, CRM automation, short-form creative pack)
- Cold Email (Subject + 3 short sentences, include portfolio link, NO placeholders like [Name] or [Company]) inside <code>...</code>
- Short DM / LinkedIn Note (1–2 sentences) inside <code>...</code>
- Source link using <a href="URL">Signal</a> OUTSIDE <code> tags.

STRICT TELEGRAM HTML RULES:
- Use ONLY <b>, <code>, and <a href="URL">...</a>.
- NEVER nest <a href> inside <code>.
- NO markdown asterisks or ``` fences.
- Keep total output under 3500 characters.
Start with: <b>📣 Daily Client Outreach Pack</b>"""

    models = ["gemini-2.5-flash", "gemini-2.5-flash-lite"]
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode()

    last_error = None
    for model in models:
        url = f"[https://generativelanguage.googleapis.com/v1beta/models/](https://generativelanguage.googleapis.com/v1beta/models/){model}:generateContent?key={GEMINI_API_KEY}"
        for attempt in range(3):
            try:
                req = urllib.request.Request(
                    url,
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=90) as resp:
                    result = json.loads(resp.read().decode())
                return result["candidates"][0]["content"]["parts"][0]["text"]
            except Exception as e:
                last_error = e
                print(f"{model} attempt {attempt + 1} failed: {e}")
                time.sleep(5 * (attempt + 1))

    raise last_error


def clean_telegram_html(text):
    text = re.sub(r"^```(?:html)?\s*|\s*```$", "", text.strip(), flags=re.I)

    def unnest_links(match):
        inner = match.group(1)
        links = re.findall(r'<a\s+href="[^"]+">.*?</a>', inner, flags=re.S)
        stripped = re.sub(r'<a\s+href="[^"]+">.*?</a>', "", inner, flags=re.S).strip()
        out = f"<code>{html.escape(html.unescape(stripped))}</code>"
        if links:
            out += "\n" + " ".join(links)
        return out

    text = re.sub(r"<code>(.*?)</code>", unnest_links, text, flags=re.S)

    def fix_href(match):
        url = html.unescape(match.group(1))
        label = re.sub(r"<[^>]+>", "", match.group(2)).strip() or "Signal"
        if "[news.google.com/rss/articles/](https://news.google.com/rss/articles/)" in url:
            url = "[https://www.google.com/search?q=](https://www.google.com/search?q=)" + urllib.parse.quote_plus(label)
        return f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'

    text = re.sub(r'<a\s+href="([^"]+)">(.*?)</a>', fix_href, text, flags=re.S)

    for tag in ("b", "code"):
        opens = len(re.findall(rf"<{tag}>", text))
        closes = len(re.findall(rf"</{tag}>", text))
        if opens > closes:
            text += f"</{tag}>" * (opens - closes)
    return text


def send_telegram(text):
    url = f"[https://api.telegram.org/bot](https://api.telegram.org/bot){TELEGRAM_BOT_TOKEN}/sendMessage"
    cleaned = clean_telegram_html(text)

    chunks = []
    while len(cleaned) > 3800:
        split_at = cleaned.rfind("\n\n", 0, 3800)
        if split_at == -1:
            split_at = 3800
        chunks.append(cleaned[:split_at])
        cleaned = cleaned[split_at:].lstrip()
    chunks.append(cleaned)

    for chunk in chunks:
        payload = urllib.parse.urlencode(
            {
                "chat_id": TELEGRAM_CHAT_ID,
                "text": chunk,
                "parse_mode": "HTML",
                "disable_web_page_preview": "true",
            }
        ).encode()
        try:
            req = urllib.request.Request(url, data=payload, method="POST")
            with urllib.request.urlopen(req, timeout=20) as resp:
                print("Telegram status:", resp.status)
        except urllib.error.HTTPError as e:
            plain = re.sub(r"<[^>]+>", "", chunk)
            fallback = urllib.parse.urlencode(
                {
                    "chat_id": TELEGRAM_CHAT_ID,
                    "text": plain[:4000],
                    "disable_web_page_preview": "true",
                }
            ).encode()
            req = urllib.request.Request(url, data=fallback, method="POST")
            with urllib.request.urlopen(req, timeout=20) as resp:
                print("Telegram fallback status:", resp.status, "err:", e.code)


def main():
    seen = load_seen()
    by_source = {}
    for name, url in OUTREACH_FEEDS:
        items = [s for s in fetch_rss(name, url) if s["url"] not in seen]
        if items:
            by_source[name] = items

    signals = []
    max_len = max((len(v) for v in by_source.values()), default=0)
    for i in range(max_len):
        for name, items in by_source.items():
            if i < len(items):
                signals.append(items[i])

    if not signals:
        print("No new outreach signals found.")
        return

    selected = signals[:24]
    pack = ask_gemini(selected)
    send_telegram(pack)

    for s in selected:
        seen.add(s["url"])
    save_seen(seen)


if __name__ == "__main__":
    main()
