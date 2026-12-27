"""J.A.R.V.I.S - bolne aur sunne wala desktop assistant (Groq free tier + Python).

Chalane ke tareeke:
    python jarvis.py          -> mic se baat karo
    python jarvis.py --text   -> type karke baat karo (mic test ki zaroorat nahi)
"""

import asyncio
import io
import json
import os
import platform
import queue
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
import wave
import webbrowser
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus


# ---------- Settings (yahan se badal sakte ho) ----------
CHAT_MODEL = "openai/gpt-oss-20b"           # sochne / jawab dene wala model
STT_MODEL = "whisper-large-v3-turbo"        # aawaz -> text
VOICE = "hi-IN-MadhurNeural"        # ladki ki aawaz ke liye: hi-IN-SwaraNeural
SAMPLE_RATE = 16000
SILENCE_SECONDS = 1.3               # itni der chup rahe to recording band
MAX_WAIT_SECONDS = 8                # itni der tak kuch na bole to cancel
MAX_RECORD_SECONDS = 30
EXIT_WORDS = {"exit", "quit", "bye", "band karo", "बंद करो", "बाय"}

SYSTEM_PROMPT = (
    "You are JARVIS, a friendly desktop assistant. Talk like a real person: short, "
    "natural, 1-3 sentences, no markdown, no emojis, because your reply is spoken aloud. "
    "If the user speaks Hindi or Hinglish, reply in Hindi written in Devanagari. "
    "If they speak English, reply in English. "
    "Use the tools to open websites or apps, or to search. "
    "To open WhatsApp, open web.whatsapp.com. Never claim you did "
    "something unless a tool result confirms it."
)

# Sirf yahi apps khulenge (safety ke liye koi random command nahi chalti)
APPS = {
    "Windows": {"notepad": ["notepad"], "calculator": ["calc"], "paint": ["mspaint"],
                "file explorer": ["explorer"]},
    "Darwin": {"notepad": ["open", "-a", "TextEdit"],
               "calculator": ["open", "-a", "Calculator"],
               "file explorer": ["open", "."]},
    "Linux": {"notepad": ["gedit"], "calculator": ["gnome-calculator"],
              "file explorer": ["xdg-open", "."]},
}.get(platform.system(), {})


# ---------- Tools: JARVIS ke "haath" ----------
def open_website(url):
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return "Website opened" if webbrowser.open(url) else "Could not open the browser"


def search_web(query, site="google"):
    base = {"google": "https://www.google.com/search?q=",
            "youtube": "https://www.youtube.com/results?search_query="}
    return open_website(base.get(site, base["google"]) + quote_plus(query))


def open_app(name):
    command = APPS.get(name.lower())
    if not command:
        return f"App not allowed. Available: {', '.join(APPS)}"
    subprocess.Popen(command)
    return f"{name} opened"


FUNCTIONS = {"open_website": open_website, "search_web": search_web, "open_app": open_app}


def tool(name, description, properties, required):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required}}}


TOOLS = [
    tool("open_website", "Open a website in the browser",
         {"url": {"type": "string"}}, ["url"]),
    tool("search_web", "Show search results in the browser (Google or YouTube)",
         {"query": {"type": "string"},
          "site": {"type": "string", "enum": ["google", "youtube"]}}, ["query"]),
    tool("open_app", "Open an app on this computer",
         {"name": {"type": "string", "enum": list(APPS) or ["none"]}}, ["name"]),
]


# ---------- Groq se baat (sirf Python ke built-in tools) ----------
def call_groq(key, endpoint, body, content_type):
    request = urllib.request.Request(
        "https://api.groq.com/openai/v1/" + endpoint, data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": content_type,
                 "User-Agent": "jarvis/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"Groq error {error.code}: {detail}") from None


def transcribe(key, audio):
    boundary = uuid.uuid4().hex
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="model"\r\n\r\n'
        f'{STT_MODEL}\r\n--{boundary}\r\nContent-Disposition: form-data; '
        'name="file"; filename="speech.wav"\r\nContent-Type: audio/wav\r\n\r\n'
    ).encode() + audio + f"\r\n--{boundary}--\r\n".encode()
    return call_groq(key, "audio/transcriptions", body,
                     f"multipart/form-data; boundary={boundary}")["text"].strip()


# ---------- Dimaag ----------
def ask_jarvis(key, history, user_text):
    history.append({"role": "user", "content": user_text})
    # Purani baatein hatao, par hamesha user message se shuru rakho
    while len(history) > 20:
        history.pop(0)
        while history and history[0]["role"] != "user":
            history.pop(0)

    system = f"{SYSTEM_PROMPT} Current date and time: {datetime.now():%A %d %B %Y, %I:%M %p}."
    for _ in range(4):
        payload = {
            "model": CHAT_MODEL,
            "messages": [{"role": "system", "content": system}] + history,
            "tools": TOOLS,
            "reasoning_effort": "low",  # fast jawab
        }
        reply = call_groq(key, "chat/completions", json.dumps(payload).encode(),
                          "application/json")["choices"][0]["message"]
        history.append({k: reply[k] for k in ("role", "content", "tool_calls") if reply.get(k)})
        if not reply.get("tool_calls"):
            return reply.get("content") or ""
        for call in reply["tool_calls"]:
            try:
                args = json.loads(call["function"]["arguments"])
                result = FUNCTIONS[call["function"]["name"]](**args)
            except Exception as error:
                result = f"Failed: {error}"
            history.append({"role": "tool", "tool_call_id": call["id"], "content": result})
    return "माफ़ करना, ये काम पूरा नहीं हो पाया।"


# ---------- Kaan (mic) ----------
def listen(key):
    import numpy as np
    import sounddevice as sd

    chunks = queue.Queue()

    def callback(data, frames, time_info, status):
        chunks.put(data.copy())

    block = SAMPLE_RATE // 10  # 0.1 second
    recorded, speaking, silent, waited = [], False, 0, 0
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                        blocksize=block, callback=callback):
        # Pehle 0.5 sec kamre ka shor naapo
        noise = [np.abs(chunks.get()).mean() for _ in range(5)]
        threshold = max(float(np.median(noise)) * 3, 200)
        print("Boliye...")
        while True:
            data = chunks.get()
            loud = np.abs(data).mean() > threshold
            recorded.append(data)
            if loud:
                speaking, silent = True, 0
            elif speaking:
                silent += 1
            else:
                waited += 1
                recorded = recorded[-5:]  # bolne se pehle ka thoda hissa rakho
            if speaking and silent >= SILENCE_SECONDS * 10:
                break
            if not speaking and waited >= MAX_WAIT_SECONDS * 10:
                return ""
            if len(recorded) >= MAX_RECORD_SECONDS * 10:
                break

    audio = io.BytesIO()
    with wave.open(audio, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(np.concatenate(recorded).tobytes())
    return transcribe(key, audio.getvalue())


# ---------- Aawaz ----------
def play_mp3(path):
    if platform.system() == "Windows":
        # Windows ka apna player, koi extra package nahi chahiye
        import ctypes

        send = ctypes.windll.winmm.mciSendStringW
        for command in (f'open "{path}" type mpegvideo alias reply', "play reply wait"):
            code = send(command, None, 0, None)
            if code:
                send("close reply", None, 0, None)
                raise RuntimeError(f"Windows player error {code}")
        send("close reply", None, 0, None)
    else:
        import pygame

        pygame.mixer.init()
        pygame.mixer.music.load(path)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            pygame.time.wait(100)
        pygame.mixer.quit()


def speak(text):
    print(f"JARVIS: {text}")
    if not text:
        return
    try:
        import edge_tts

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "reply.mp3")
            asyncio.run(edge_tts.Communicate(text, VOICE).save(path))
            play_mp3(path)
    except Exception as error:
        print(f"(Aawaz nahi chali: {error})")


def load_api_key():
    key = os.getenv("GROQ_API_KEY", "").strip()
    key_file = Path(__file__).with_name("api_key.txt")
    if not key and key_file.exists():
        key = key_file.read_text(encoding="utf-8-sig").strip()
    if not key.startswith("gsk_"):
        sys.exit("API key nahi mili. api_key.txt me apni Groq key (gsk_...) paste karo.")
    return key


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    text_mode = "--text" in sys.argv
    key = load_api_key()
    history = []
    speak("नमस्ते! मैं जार्विस हूँ। बताइए, क्या करना है?")

    while True:
        try:
            if text_mode:
                user_text = input("\nAap: ").strip()
            else:
                typed = input("\nEnter dabao aur bolo (ya type karo): ").strip()
                user_text = typed or listen(key)
                if user_text and not typed:
                    print(f"Aap: {user_text}")
            if not user_text:
                continue
            if user_text.lower().strip(" .!।") in EXIT_WORDS:
                speak("अलविदा!")
                break
            speak(ask_jarvis(key, history, user_text))
        except (KeyboardInterrupt, EOFError):
            break
        except Exception as error:
            print(f"Error: {error}")
            # Adhoori history agle request ko kharab na kare
            history.clear()


if __name__ == "__main__":
    main()
