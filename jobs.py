import json
import os
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

SEEN_FILE = "seen_jobs.json"

# Your skill profile used to score and tailor applications
USER_PROFILE = """
Skills & Experience:
- Web Design & Sales Funnels: Systeme.io, WordPress (Elementor, Astra), Hostinger Website Builder, HTML/CSS
- CRM & Email Automation: GoHighLevel, Mailchimp, Fillout, ManyChat, webhook/form integrations
- Content & Media: Short-form video editing (CapCut), Canva Pro, graphic design, AI content & video workflows
- AI Data Annotation & Evaluation: Outlier (generalist, S2S, evaluation), QA review, prompt/response evaluation
- Portfolio: https://michaelpage.systeme.io/portfolio
- Looking for: Remote freelance, contract, or part-time/full-time roles in web/funnel design, marketing automation, CRM setup, digital marketing, or AI evaluation/content review.
"""

JOB_FEEDS = [
    ("We Work Remotely - Design", "https://weworkremotely.com/categories/remote-design-jobs.rss"),
    ("We Work Remotely - Marketing", "https://weworkremotely.com/categories/remote-sales-and-marketing-jobs.rss"),
    ("We Work Remotely - Other", "https://weworkremotely.com/categories/remote-other-jobs.rss"),
    ("Remotive - Design", "https://remotive.com/remote-jobs/feed/design"),
    ("Remotive - Marketing", "https://remotive.com/remote-jobs/feed/marketing"),
    ("HN Who Is Hiring", "https://hnrss.org/whoishiring/jobs"),
    # --- LinkedIn Hiring Posts via Google News RSS (Last 2 Days) ---
    ("LinkedIn - Web/WordPress/Funnel", "https://news.google.com/rss/search?q=site:linkedin.com/posts+%22hiring%22+%22remote%22+(%22wordpress%22+OR+%22funnel%22+OR+%22web+designer%22+OR+%22systeme.io%22)+(Nigeria+OR+US+OR+UK)+when:2d&hl=en-US&gl=US&ceid=US:en"),
    ("LinkedIn - Landing & Sales Pages", "https://news.google.com/rss/search?q=site:linkedin.com/posts+%22hiring%22+%22remote%22+(%22landing+page%22+OR+%22sales+page%22+OR+%22sales+funnel%22)+(Nigeria+OR+US+OR+UK)+when:2d&hl=en-US&gl=US&ceid=US:en"),
    ("LinkedIn - SEO & Marketing Auto", "https://news.google.com/rss/search?q=site:linkedin.com/posts+%22hiring%22+%22remote%22+(%22SEO%22+OR+%22GoHighLevel%22+OR+%22email+marketing%22+OR+%22automation%22)+(Nigeria+OR+US+OR+UK)+when:2d&hl=en-US&gl=US&ceid=US:en"),
    ("LinkedIn - Graphics, Video & AI", "https://news.google.com/rss/search?q=site:linkedin.com/posts+%22hiring%22+%22remote%22+(%22graphic+design%22+OR+%22graphics+designer%22+OR+%22video+editor%22+OR+%22CapCut%22+OR+%22AI+content%22+OR+%22Canva%22)+(Nigeria+OR+US+OR+UK)+when:2d&hl=en-US&gl=US&ceid=US:en"),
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
            url, headers={"User-Agent": "JobTailorBot/1.0"}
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
                items.append(
                    {"source": source_name, "title": title, "url": link.strip()}
                )
    except Exception as e:
        print(f"Error fetching {source_name}: {e}")
    return items


def ask_gemini(jobs):
    prompt = f"""You are a sharp remote-job scout and application writer.

CANDIDATE PROFILE:
{USER_PROFILE}

FRESH REMOTE JOB POSTINGS:
{json.dumps(jobs, indent=2)}

TASK:
1. Score the jobs against the candidate's profile and pick the TOP 3 strongest matches (skip heavy software engineering, senior devops, or unrelated roles).
2. For each of the 3 picks, write:
   - A 1-line fit score (e.g., 9/10) + why it fits.
   - 2 quick resume bullet tweaks tailored to that exact role.
   - A short, natural, ready-to-paste cover letter opener / application message (3–4 sentences) inside <code> tags. Include the portfolio link where relevant. No fake placeholders like [Your Name].

Format using clean Telegram HTML (<b>bold</b>, <code>copyable text</code>, and <a href="URL">Apply here</a> — NO markdown asterisks, keep total length under 3600 characters):
Start with: <b>🎯 Daily Job Match & Tailoring</b>"""

    models = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode()

    last_error = None
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_API_KEY}"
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


import html
import re


def clean_telegram_html(text):
    # Remove any ```html fences Gemini sometimes adds
    text = re.sub(r"^```(?:html)?\s*|\s*```$", "", text.strip(), flags=re.I)

    # Pull <a href="...">...</a> out of <code>...</code> blocks if Gemini nested them
    def unnest_links(match):
        inner = match.group(1)
        links = re.findall(r'<a\s+href="[^"]+">.*?</a>', inner, flags=re.S)
        stripped = re.sub(r'<a\s+href="[^"]+">.*?</a>', "", inner, flags=re.S).strip()
        out = f"<code>{stripped}</code>"
        if links:
            out += "\n" + " ".join(links)
        return out

    text = re.sub(r"<code>(.*?)</code>", unnest_links, text, flags=re.S)

    # Replace fragile Google News article redirects inside hrefs with clean search URLs
    def fix_href(match):
        url = html.unescape(match.group(1))
        label = match.group(2)
        if "[news.google.com/rss/articles/](https://news.google.com/rss/articles/)" in url:
            q = urllib.parse.quote_plus(f"{label} site:linkedin.com")
            url = f"[https://www.google.com/search?q=](https://www.google.com/search?q=){q}"
        return f'<a href="{html.escape(url, quote=True)}">{label}</a>'

    text = re.sub(r'<a\s+href="([^"]+)">(.*?)</a>', fix_href, text, flags=re.S)

    # Balance <b> and <code> tags so Telegram HTML parsing never 400s
    for tag in ("b", "code"):
        opens = len(re.findall(rf"<{tag}>", text))
        closes = len(re.findall(rf"</{tag}>", text))
        if opens > closes:
            text += f"</{tag}>" * (opens - closes)
    return text


def send_telegram(text):
    url = f"[https://api.telegram.org/bot](https://api.telegram.org/bot){TELEGRAM_BOT_TOKEN}/sendMessage"
    cleaned = clean_telegram_html(text)

    # Split into chunks under Telegram's 4096-char limit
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
    for name, url in JOB_FEEDS:
        items = [j for j in fetch_rss(name, url) if j["url"] not in seen]
        if items:
            by_source[name] = items

    # Round-robin across sources so no single board crowds out the rest
    new_jobs = []
    max_len = max((len(v) for v in by_source.values()), default=0)
    for i in range(max_len):
        for name, items in by_source.items():
            if i < len(items):
                new_jobs.append(items[i])

    if not new_jobs:
        print("No new jobs found.")
        return

    selected = new_jobs[:25]
    brief = ask_gemini(selected)
    send_telegram(brief)

    for j in selected:
        seen.add(j["url"])
    save_seen(seen)


if __name__ == "__main__":
    main()
