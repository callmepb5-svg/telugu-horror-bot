import os
import json
import re
import time
import base64
import random
import asyncio
import traceback
import requests
from io import BytesIO
from PIL import Image
from google import genai
import edge_tts
from moviepy import ImageClip, AudioFileClip, concatenate_videoclips

# YouTube Data API v3 imports
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow

# ================= CONFIG =================
GEMINI_MODEL = "gemini-3.5-flash-lite"
NANO_BANANA_MODEL = "gemini-nano-banana-3"   # Paid tier (~$0.034/1K image)
VOICE_NAME = "te-IN-ShrutiNeural"
NTFY_TOPIC = "parab-telugu-horror-bot-9281" # <-- change to your private ntfy topic

PRIVACY_STATUS = "public"                   # "public", "unlisted", or "private"
CATEGORY_ID = "24"                          # 24 = Entertainment

HISTORY_FILE = "used_topics.json"
SCENES_DIR = "generated_scenes"
AUDIO_FILE = "narration.mp3"
OUTPUT_VIDEO = "final_nano_horror.mp4"
CLIENT_SECRETS_FILE = "client_secrets.json"
TOKEN_FILE = "token.json"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

os.makedirs(SCENES_DIR, exist_ok=True)
# ==========================================

def notify(title, message, priority="default", tags="bell"):
    """Send an instant push notification to your phone via ntfy.sh."""
    try:
        requests.post(
            f"https://ntfy.sh/{NTFY_TOPIC}",
            data=message.encode("utf-8"),
            headers={
                "Title": title,
                "Priority": priority,
                "Tags": tags,
            },
            timeout=10,
        )
    except Exception as e:
        print(f"[Notify failed]: {e}")

def get_gemini_client():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set.")
    return genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})

def get_youtube_service():
    """Authenticate with YouTube using existing token.json / client_secrets.json."""
    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CLIENT_SECRETS_FILE):
                raise FileNotFoundError(f"Missing {CLIENT_SECRETS_FILE} in this folder.")
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRETS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(TOKEN_FILE, "w", encoding="utf-8") as token:
            token.write(creds.to_json())
    return build("youtube", "v3", credentials=creds)

def generate_story_and_prompts(client):
    """Step 1: Gemini writes a unique Telugu horror story + 4 matching image prompts."""
    used = []
    if os.path.exists(HISTORY_FILE):
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            used = json.load(f)

    themes = [
        "haunted railway station at 2 AM",
        "cursed village well in monsoon rain",
        "ghost call from a dead relative's phone",
        "abandoned hostel room after midnight",
        "temple bell ringing on its own at 3 AM",
        "a mirror that reflects a different room",
    ]
    theme = random.choice(themes)
    avoid = "\n- ".join(used[-15:]) if used else "None yet"

    prompt = f"""
Write a brand-new, chilling Telugu horror story for a 40-50 second YouTube Short (about 90-115 Telugu words).
Theme: {theme}
Do NOT repeat these previous titles:
- {avoid}

Return ONLY valid JSON with these exact keys:
{{
  "title": "Catchy Telugu horror title with #Shorts",
  "description": "2-sentence Telugu teaser + #TeluguHorror #HorrorShorts #Shorts",
  "tags": ["telugu horror", "telugu ghost story", "horror shorts", "shorts"],
  "script": "Full natural spoken Telugu narration (no emojis, no stage directions)",
  "scene_prompts": [
    "Vertical 9:16 dark cinematic horror image prompt for scene 1 (English)",
    "Vertical 9:16 dark cinematic horror image prompt for scene 2 (English)",
    "Vertical 9:16 dark cinematic horror image prompt for scene 3 (English)",
    "Vertical 9:16 dark cinematic horror image prompt for scene 4 (English)"
  ]
}}
"""
    resp = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", resp.text.strip(), flags=re.IGNORECASE).strip()
    data = json.loads(raw)

    used.append(data["title"])
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(used, f, ensure_ascii=False, indent=2)

    return data

def generate_nano_banana_images(client, scene_prompts):
    """Step 2: Generate 4 story-matched vertical images using Nano Banana."""
    image_paths = []
    for idx, p in enumerate(scene_prompts, start=1):
        print(f"Generating Nano Banana scene {idx}/{len(scene_prompts)}...")
        interaction = client.interactions.create(
            model=NANO_BANANA_MODEL,
            input=f"{p}. Dark atmospheric horror style, vertical 9:16 portrait composition, no text, no watermarks.",
        )

        img_saved = False
        out_path = os.path.join(SCENES_DIR, f"scene_{idx}.png")
        for output in getattr(interaction, "outputs", []):
            data_b64 = getattr(output, "data", None)
            if data_b64:
                img_bytes = base64.b64decode(data_b64) if isinstance(data_b64, str) else data_b64
                img = Image.open(BytesIO(img_bytes)).convert("RGB")
                img = img.resize((1080, 1920), Image.Resampling.LANCZOS)
                img.save(out_path, "PNG")
                image_paths.append(out_path)
                img_saved = True
                break

        if not img_saved:
            raise RuntimeError(f"No image returned by Nano Banana for scene {idx}.")

    return image_paths

async def _tts_async(text):
    communicate = edge_tts.Communicate(text, VOICE_NAME)
    await communicate.save(AUDIO_FILE)

def generate_voiceover(script_text):
    """Step 3: Create Telugu narration MP3 via Edge-TTS."""
    for attempt in range(3):
        try:
            asyncio.run(_tts_async(script_text))
            return
        except Exception as e:
            if attempt == 2:
                raise
            print(f"TTS retry {attempt+1}/3 after error: {e}")
            time.sleep(5)

def build_video(image_paths):
    """Step 4: Combine Nano Banana images + Telugu audio into a 9:16 MP4."""
    audio = AudioFileClip(AUDIO_FILE)
    per_scene = audio.duration / len(image_paths)

    clips = [ImageClip(path).with_duration(per_scene) for path in image_paths]
    video = concatenate_videoclips(clips, method="compose").with_audio(audio)
    video.write_videofile(
        OUTPUT_VIDEO,
        fps=24,
        codec="libx264",
        audio_codec="aac",
        logger=None,
    )
    audio.close()
    video.close()
    return round(per_scene * len(image_paths), 1)

def upload_to_youtube(video_path, meta):
    """Step 5: Upload the Short directly to YouTube as Public."""
    youtube = get_youtube_service()
    title = meta["title"][:100]  # YouTube API title limit
    description = meta.get("description", "")
    tags = meta.get("tags", ["telugu horror", "shorts"])

    body =