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


#
