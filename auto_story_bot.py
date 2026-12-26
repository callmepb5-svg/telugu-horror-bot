import asyncio
import base64
import json
import os
import random
import re
from io import BytesIO
from urllib.parse import quote

import edge_tts
import requests
from google import genai
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from moviepy import AudioFileClip, ImageClip, concatenate_videoclips
from PIL import Image, ImageDraw

# ---------------- CONFIG ----------------
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()

GEMINI_MODEL = "gemini-3.5-flash-lite"
NANO_BANANA_MODEL = "gemini-nano-banana-3"
USE_NANO_BANANA = False  # Set True only if Nano Banana quota/billing is active

VOICE = "te-IN-MohanNeural"
SCENES_DIR = "generated_scenes"
AUDIO_PATH = "narration.mp3"
VIDEO_PATH = "final_nano_horror.mp4"
USED_TOPICS_FILE = "used_topics.json"

CLIENT_SECRETS_FILE = "client_secrets.json"
TOKEN_FILE = "token.json"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

HORROR_THEMES = [
    "an abandoned railway station in Andhra Pradesh after midnight",
    "a haunted banyan tree on the outskirts of a Telugu village",
    "a mysterious midnight knock at an old tiled-roof house",
    "a cursed mirror found inside an antique village attic",
    "a shadowy figure standing at the end of a foggy village road",
    "a silent temple bell that rings by itself at 3 AM",
    "an empty last bus running through a dark forest highway",
    "a well in an old courtyard that echoes someone's name",
    "footprints appearing inside a locked room every morning",
    "a glowing lantern moving alone across a deserted paddy field",
]

os.makedirs(SCENES_DIR, exist_ok=True)


# ---------------- NOTIFICATIONS ----------------
def notify(title, message, priority="default"):
    print(f"[{title}] {message}")
    if not NTFY_TOPIC:
        return
    try:
        requests.post(
            f"https://ntfy.sh/{NTFY_TOPIC}",
            data=message.encode("utf-8"),
            headers={"Title": title, "Priority": priority},
            timeout=10,
        )
    except Exception as e:
        print(f"ntfy error: {e}")


# ---------------- TOPIC TRACKING ----------------
def pick_theme():
    used = []
    if os.path.exists(USED_TOPICS_FILE):
        try:
            with open(USED_TOPICS_FILE, "r", encoding="utf-8") as f:
                used = json.load(f)
        except Exception:
            used = []

    available = [t for t in HORROR_THEMES if t not in used]
    if not available:
        used = []
        available = list(HORROR_THEMES)

    choice = random.choice(available)
    used.append(choice)
    with open(USED_TOPICS_FILE, "w", encoding="utf-8") as f:
        json.dump(used, f, ensure_ascii=False, indent=2)
    return choice


# ---------------- STEP 1: STORY & METADATA ----------------
def generate_story_and_metadata(client, theme):
    prompt = f"""
You are a Telugu horror Shorts writer. Create a suspenseful, creepy horror story based on: "{theme}".
Return ONLY valid JSON with these exact keys (no markdown fences, no extra text):
{{
  "title": "Catchy Telugu horror YouTube Shorts title with #Shorts (under 90 chars)",
  "description": "Short suspenseful Telugu description with hashtags #TeluguHorror #HorrorStories #Shorts",
  "tags": ["telugu horror", "telugu ghost stories", "shorts", "horror"],
  "story_telugu": "A gripping 45-to-55-second horror story written in natural spoken Telugu (around 90 to 120 words). No stage directions, no emojis.",
  "scene_prompts": [
    "Detailed English visual prompt for scene 1 (vertical 9:16, dark horror atmosphere, cinematic, no text)",
    "Detailed English visual prompt for scene 2 (vertical 9:16, dark horror atmosphere, cinematic, no text)",
    "Detailed English visual prompt for scene 3 (vertical 9:16, dark horror atmosphere, cinematic, no text)",
    "Detailed English visual prompt for scene 4 (vertical 9:16, dark horror atmosphere, cinematic, no text)"
  ]
}}
"""
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
    )
    raw = response.text.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    data = json.loads(raw)
    return data


# ---------------- STEP 2: IMAGES ----------------
def _create_fallback_image(prompt, out_path, idx):
    """Fallback 1: Free Pollinations.ai image. Fallback 2: Dark Pillow canvas."""
    try:
        styled = f"{prompt}, dark horror atmosphere, vertical 9:16, cinematic, no text"
        url = (
            f"https://image.pollinations.ai/prompt/{quote(styled)}"
            f"?width=1080&height=1920&nologo=true&seed={random.randint(1, 999999)}"
        )
        resp = requests.get(url, timeout=30)
        if resp.status_code == 200 and resp.headers.get("content-type", "").startswith("image"):
            img = Image.open(BytesIO(resp.content)).convert("RGB")
            img = img.resize((1080, 1920), Image.Resampling.LANCZOS)
            img.save(out_path, "PNG")
            print(f"Scene {idx}: generated via Pollinations.")
            return out_path
    except Exception as e:
        print(f"Scene {idx}: Pollinations failed ({e}).")

    # Fallback 2: Guaranteed local dark atmospheric gradient
    img = Image.new("RGB", (1080, 1920), (8, 8, 12))
    draw = ImageDraw.Draw(img)
    for y in range(1920):
        r = max(5, int(38 - (abs(y - 960) / 960) * 32))
        g = max(2, int(8 - (abs(y - 960) / 960) * 6))
        b = max(4, int(14 - (abs(y - 960) / 960) * 10))
        draw.line([(0, y), (1080, y)], fill=(r, g, b))
    img.save(out_path, "PNG")
    print(f"Scene {idx}: generated via local dark gradient fallback.")
    return out_path


def generate_images(client, scene_prompts):
    image_paths = []
    for idx, p in enumerate(scene_prompts, start=1):
        out_path = os.path.join(SCENES_DIR, f"scene_{idx}.png")
        print(f"Generating scene {idx}/{len(scene_prompts)}...")
        img_saved = False

        if USE_NANO_BANANA:
            try:
                interaction = client.interactions.create(
                    model=NANO_BANANA_MODEL,
                    input=f"{p}. Dark atmospheric horror style, vertical 9:16 portrait composition, no text, no watermarks.",
                )
                for output in getattr(interaction, "outputs", []):
                    data_b64 = getattr(output, "data", None)
                    if data_b64:
                        img_bytes = base64.b64decode(data_b64) if isinstance(data_b64, str) else data_b64
                        img = Image.open(BytesIO(img_bytes)).convert("RGB")
                        img = img.resize((1080, 1920), Image.Resampling.LANCZOS)
                        img.save(out_path, "PNG")
                        image_paths.append(out_path)
                        img_saved = True
                        print(f"Scene {idx}: generated via Nano Banana.")
                        break
            except Exception as e:
                print(f"Scene {idx}: Nano Banana error ({e}). Switching to fallback...")

        if not img_saved:
            _create_fallback_image(p, out_path, idx)
            image_paths.append(out_path)

    return image_paths


# ---------------- STEP 3: TELUGU AUDIO ----------------
async def _tts_async(text, out_path):
    communicate = edge_tts.Communicate(text, VOICE, rate="-5%")
    await communicate.save(out_path)


def generate_audio(text, out_path=AUDIO_PATH):
    print("Generating Telugu audio with Edge-TTS...")
    asyncio.run(_tts_async(text, out_path))
    return out_path


# ---------------- STEP 4: VIDEO ASSEMBLY ----------------
def build_video(image_paths, audio_path, out_path=VIDEO_PATH):
    print("Assembling vertical Short with MoviePy...")
    audio_clip = AudioFileClip(audio_path)
    duration_per_scene = audio_clip.duration / len(image_paths)

    clips = [
        ImageClip(img_path).with_duration(duration_per_scene)
        for img_path in image_paths
    ]
    video = concatenate_videoclips(clips, method="compose").with_audio(audio_clip)
    video.write_videofile(
        out_path,
        fps=24,
        codec="libx264",
        audio_codec="aac",
        threads=2,
        logger=None,
    )
    video.close()
    audio_clip.close()
    for c in clips:
        c.close()
    return out_path


# ---------------- STEP 5: YOUTUBE UPLOAD ----------------
def get_youtube_service():
    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRETS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(TOKEN_FILE, "w", encoding="utf-8") as token:
            token.write(creds.to_json())

    return build("youtube", "v3", credentials=creds)


def upload_to_youtube(video_path, meta):
    print("Uploading to YouTube...")
    youtube = get_youtube_service()
    body = {
        "snippet": {
            "title": meta.get("title", "Telugu Horror Story #Shorts")[:95],
            "description": meta.get("description", "#TeluguHorror #Shorts"),
            "tags": meta.get("tags", ["telugu horror", "shorts"]),
            "categoryId": "24",  # Entertainment
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(video_path, mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = request.execute()
    video_id = response.get("id")
    return f"https://youtube.com/shorts/{video_id}"


# ---------------- MAIN PIPELINE ----------------
def run_pipeline():
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")

    notify("Bot Started", "Starting Telugu horror Short generation...")
    client = genai.Client(api_key=GEMINI_API_KEY)

    try:
        theme = pick_theme()
        print(f"Theme: {theme}")

        meta = generate_story_and_metadata(client, theme)
        notify("Story Ready", meta.get("title", "Story generated"))

        image_paths = generate_images(client, meta["scene_prompts"])
        notify("Images Ready", f"Generated {len(image_paths)} vertical horror scenes.")

        generate_audio(meta["story_telugu"], AUDIO_PATH)
        notify("Audio Ready", "Telugu voiceover created.")

        build_video(image_paths, AUDIO_PATH, VIDEO_PATH)
        notify("Video Ready", f"Rendered {VIDEO_PATH}. Uploading to YouTube...")

        yt_url = upload_to_youtube(VIDEO_PATH, meta)
        notify("Uploaded Public!", f"Live on YouTube: {yt_url}", priority="high")
        print(f"SUCCESS: {yt_url}")

    except Exception as e:
        notify("Bot Failed", str(e)[:500], priority="high")
        raise


if __name__ == "__main__":
    run_pipeline()