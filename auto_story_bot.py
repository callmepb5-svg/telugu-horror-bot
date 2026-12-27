import os
import json
import subprocess
import requests
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

NTFY_TOPIC = os.environ["NTFY_TOPIC"]

def notify(title, message):
    requests.post(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=message.encode("utf-8"),
        headers={"Title": title, "Priority": "high"}
    )

def create_video():
    # 1. Generate Telugu voiceover
    text = "ఆ రాత్రి అద్దంలో నా ప్రతిబింబం నాకంటే ఒక సెకను ఆలస్యంగా కదిలింది..."
    subprocess.run([
        "edge-tts",
        "--voice", "te-IN-MohanNeural",
        "--text", text,
        "--write-media", "voice.mp3"
    ], check=True)

    # 2. Animate scene.jpg into a 9:16 vertical video using FFmpeg zoompan
    subprocess.run([
        "ffmpeg", "-y",
        "-loop", "1", "-i", "scene.jpg",
        "-i", "voice.mp3",
        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,zoompan=z='min(zoom+0.001,1.15)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920",
        "-c:v", "libx264", "-tune", "stillimage",
        "-c:a", "aac", "-b:a", "192k",
        "-pix_fmt", "yuv420p", "-shortest",
        "output.mp4"
    ], check=True)

def upload_to_youtube(file_path, title, description):
    token_data = json.loads(os.environ["YOUTUBE_TOKEN_JSON"])
    creds = Credentials.from_authorized_user_info(token_data, ["https://www.googleapis.com/auth/youtube.upload"])
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())

    youtube = build("youtube", "v3", credentials=creds)
    body = {
        "snippet": {
            "title": title,
            "description": description,
            "categoryId": "24"  # Entertainment
        },
        "status": {
            "privacyStatus": "public"  # Change to "private" or "unlisted" for testing
        }
    }
    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=MediaFileUpload(file_path, chunksize=-1, resumable=True)
    )
    response = request.execute()
    return f"https://youtube.com/shorts/{response['id']}"

if __name__ == "__main__":
    try:
        create_video()
        url = upload_to_youtube("output.mp4", "భయానక అద్దం #shorts #teluguhorror", "Automated Telugu Horror Short")
        notify("YouTube Upload Complete", f"Video is live: {url}")
        print("Success:", url)
    except Exception as e:
        notify("YouTube Bot Failed", str(e))
        raise
