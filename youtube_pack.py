import base64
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

MAX_IMAGES_PER_RUN = 12  # Controls API quota and repo size
STATE_FILE = "yt_state.json"

RESEARCH_FEEDS = [
    "https://news.google.com/rss/search?q=(%22personal+finance%22+OR+%22money+habits%22+OR+%22inflation%22)+when:3d&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=(%22psychology+of+money%22+OR+%22investing+for+beginners%22+OR+%22side+income%22)+when:7d&hl=en-US&gl=US&ceid=US:en",
]


def fetch_trend_headlines(limit=12):
    headlines = []
    for url in RESEARCH_FEEDS:
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "NovaRankResearch/1.0"}
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                root = ET.fromstring(resp.read())
            for item in root.findall(".//item")[:6]:
                t = (item.findtext("title") or "").strip()
                if t:
                    headlines.append(t)
        except Exception as e:
            print("Trend feed error:", e)
    return headlines[:limit]


def gemini_request(model, payload):
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={GEMINI_API_KEY}"
    )
    data = json.dumps(payload).encode()
    for attempt in range(3):
        try:
            req = urllib.request.Request(
                url,
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            print(f"{model} attempt {attempt + 1} failed: {e}")
            time.sleep(5 * (attempt + 1))
    return None


def build_episode_pack(headlines, used_topics):
    # Step 1: Plan the episode & SEO metadata
    meta_prompt = f"""You are the producer for NovaRank (@NovaRankHQ) — Long-form ONLY (target 10 minutes), money, psychology & habits ranked.
Live headlines: {json.dumps(headlines)}
Avoid recent topics: {json.dumps(used_topics[-20:])}
Return ONLY valid JSON (no markdown fences):
{{
  "topic": "...",
  "seo_title": "Keyword-first title under 65 chars",
  "alt_titles": ["...", "..."],
  "thumbnail_text": "2-4 WORD HOOK",
  "description": "Lines 1-2 with keyword, summary, chapters, and educational disclaimer",
  "tags": ["tag1", "tag2", "tag3", "tag4", "tag5", "tag6", "tag7", "tag8", "tag9", "tag10"],
  "outline": [
    "Minute 0-2: Hook & Setup",
    "Minute 2-4: #5 & #4",
    "Minute 4-6: #3",
    "Minute 6-8: #2",
    "Minute 8-10: #1 & Action Plan"
  ]
}}"""
    meta_res = gemini_request(
        "gemini-3.5-flash-lite", {"contents": [{"parts": [{"text": meta_prompt}]}]}
    )
    if not meta_res:
        return None
    meta_raw = re.sub(
        r"^```(?:json)?\s*|\s*```$",
        "",
        meta_res["candidates"][0]["content"]["parts"][0]["text"].strip(),
        flags=re.I,
    )
    pack = json.loads(meta_raw)

    # Step 2: Generate 5-second visual beats in chunks (12 beats = 1 minute per chunk)
    beats = []
    beat_num = 1
    total_chunks = 5  # 5 chunks x 12 beats = 60 beats (5 min); raise to 10 for full 10 min
    for chunk_idx in range(total_chunks):
        start_sec = chunk_idx * 60
        end_sec = start_sec + 60
        beat_prompt = f"""Topic: {pack.get('topic')}
Title: {pack.get('seo_title')}
Outline: {json.dumps(pack.get('outline', []))}
Write EXACTLY 12 beats covering seconds {start_sec} to {end_sec} (1 beat every 5 seconds).
Each beat MUST have:
- "narration": 10 to 14 spoken words (takes ~5 seconds to read aloud)
- "image_prompt": 16:9 dark charcoal (#0f172a) minimalist white stick figure with gold/cyan accents, NO text in image

Return ONLY a valid JSON array (no markdown fences):
[
  {{
    "timestamp": "MM:SS",
    "narration": "...",
    "image_prompt": "16:9 dark charcoal background, ..."
  }}
]"""
        b_res = gemini_request(
            "gemini-3.5-flash-lite", {"contents": [{"parts": [{"text": beat_prompt}]}]}
        )
        if not b_res:
            continue
        b_raw = re.sub(
            r"^```(?:json)?\s*|\s*```$",
            "",
            b_res["candidates"][0]["content"]["parts"][0]["text"].strip(),
            flags=re.I,
        )
        try:
            chunk_beats = json.loads(b_raw)
        except Exception as e:
            print(f"Chunk {chunk_idx + 1} JSON parse failed:", e)
            continue

        for i, b in enumerate(chunk_beats[:12]):
            sec = start_sec + (i * 5)
            b["beat"] = beat_num
            b["timestamp"] = f"{sec // 60}:{sec % 60:02d}"
            b["image_file"] = None
            beats.append(b)
            beat_num += 1

    pack["beats"] = beats
    return pack


def send_telegram(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = urllib.parse.urlencode(
        {
            "chat_id": TELEGRAM_CHAT_ID,
            "text": text[:3900],
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        }
    ).encode()
    with urllib.request.urlopen(
        urllib.request.Request(url, data=payload, method="POST"), timeout=20
    ) as resp:
        print("Telegram:", resp.status)


def main():
    state = (
        json.load(open(STATE_FILE))
        if os.path.exists(STATE_FILE)
        else {"episode": 0, "used_topics": []}
    )
    ep_num = state["episode"] + 1
    ep_dir = f"assets/yt_batch/ep_{ep_num:03d}"
    pack = build_episode_pack(fetch_trend_headlines(), state["used_topics"])
    if not pack:
        print("Failed to build pack.")
        return
    beats = pack.get("beats", [])
    generated = 0
    for b in beats:
        if generated >= MAX_IMAGES_PER_RUN:
            b["image_file"] = None
            continue
        out_path = os.path.join(
            ep_dir, f"beat_{int(b.get('beat', generated + 1)):02d}.png"
        )
        if generate_scene_image(b["image_prompt"], out_path):
            b["image_file"] = out_path
            generated += 1
        else:
            b["image_file"] = None
    os.makedirs(ep_dir, exist_ok=True)
    json.dump(pack, open(os.path.join(ep_dir, "manifest.json"), "w"), indent=2)
    msg = (
        f"<b>🎬 NovaRank Long-Form #{ep_num}</b>\n"
        f"<b>Title:</b> {pack.get('seo_title', '')}\n"
        f"<b>Thumb:</b> <code>{pack.get('thumbnail_text', '')}</code>\n"
        f"<b>Beats:</b> {len(beats)} | <b>Images saved:</b> {generated}\n"
        f"<b>Folder:</b> <code>{ep_dir}</code>"
    )
    send_telegram(msg)
    state["episode"] = ep_num
    state["used_topics"].append(pack.get("topic", ""))
    json.dump(state, open(STATE_FILE, "w"), indent=2)


if __name__ == "__main__":
    main()
