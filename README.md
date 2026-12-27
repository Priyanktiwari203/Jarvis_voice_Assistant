# J.A.R.V.I.S - Voice AI Desktop Assistant

A Python voice assistant for Windows that understands Hindi and English, replies aloud, and opens websites and apps. Built with AI assistance.

## Demo

https://github.com/user-attachments/assets/2f833210-f926-434b-afb9-857da953da7c

## Features
- Voice or typed input
- Speech to text with Whisper (`whisper-large-v3-turbo`)
- Replies and tool calling with `openai/gpt-oss-20b` on the Groq API
- Opens websites, searches Google and YouTube, and launches approved apps
- Spoken replies with `edge-tts`

## Setup (Windows)
1. Install Python and select "Add python.exe to PATH".
2. Create a free API key at https://console.groq.com/keys
3. In the project folder, create `api_key.txt` and paste your key into it.
4. Double-click `run.bat`. It creates a virtual environment, installs the packages and starts the assistant.

To type instead of speaking, run `run.bat --text`.

## Usage
Press Enter and speak, for example "Open Calculator". Say "bye" to exit.

## Limitations
Needs an internet connection, is subject to free API limits and has no wake word.

**Never commit `api_key.txt`.**
