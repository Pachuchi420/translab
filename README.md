# Audio Transcription Lab

Desktop toolkit for large-scale audio collection, transcription, and phonetic analysis using TikTok, YouTube, local audio files, Parakeet-MLX, WhisperX, and Praat.

---

## Overview

Audio Transcription Lab is a macOS desktop application built with Python and pywebview for:

- downloading audio from TikTok and YouTube
- bulk profile scraping
- local audio transcription
- automatic transcript generation
- Praat TextGrid export
- phonetic and acoustic analysis workflows

The application is designed primarily for linguistics, phonetics, sociophonetics, speech research, and corpus creation.

Everything runs locally on your machine.

---

# Features

## Audio Collection
- Download audio from:
  - TikTok videos
  - TikTok profiles
  - YouTube videos
- Batch processing support
- Local audio file import

## Transcription
- Fast local transcription with Parakeet-MLX
- Optional WhisperX integration for word-level alignment
- Plain text transcript export

## Phonetic Analysis
- Praat .TextGrid export
- Word-level timestamps with WhisperX
- Sentence-level timestamps with Parakeet
- Designed for:
  - vowel analysis
  - formant extraction
  - sociophonetic corpora
  - prelateral merger studies
  - automatic acoustic measurement pipelines

## Audio Filtering
- Original-sound-only TikTok filtering
- Voice Activity Detection (Silero VAD)
- Minimum word-count filtering

## Modern Desktop UI
- Native desktop window via pywebview
- No browser required
- Dark-mode interface
- Live activity log
- Real-time progress updates

---

# Requirements

## macOS
Recommended:
- macOS Sonoma or newer
- Apple Silicon (M1 / M2 / M3)

Intel Macs may work but are not officially optimized.

---

# Dependencies

## System Dependencies

### Python
Install Python 3.11 or newer:

bash brew install python 

or download from:

https://www.python.org/downloads/

---

### FFmpeg
Required for audio conversion and processing.

bash brew install ffmpeg 

---

# Installation

## 1. Clone or download the project

bash git clone <repository-url> cd audio-transcription-lab 

or simply download the ZIP and extract it.

---

## 2. Install Python dependencies

bash pip3 install pywebview yt-dlp 

---

## 3. Install transcription backend

### Recommended (Apple Silicon)

bash pip3 install parakeet-mlx 

---

## 4. Optional: Install WhisperX

WhisperX enables:
- word-level timestamps
- precise Praat alignment
- automatic formant-study workflows

Install directly inside the app or manually:

bash pip3 install torch torchaudio pip3 install faster-whisper pip3 install whisperx 

Approximate disk usage:
- ~2–3 GB including cached models

Model cache location:

text ~/.cache/huggingface/hub/ 

---

# Running the App

## Option A — Launch script

Double-click:

text Launch.command 

If macOS blocks it:
- right-click
- select “Open”
- approve the security prompt once

---

## Option B — Terminal

bash python3 app.py 

---

# Usage

## Videos & URLs
Paste TikTok or YouTube links:

text https://www.tiktok.com/@user/video/... https://www.youtube.com/watch?v=... 

Then:
1. choose output folder
2. select audio format
3. enable transcription if desired
4. click Run

---

## TikTok Profile Mode
Paste a TikTok profile URL:

text https://www.tiktok.com/@username 

The application automatically:
- fetches all video URLs
- downloads audio
- transcribes content
- exports TextGrids if enabled

---

## Upload Mode
Import local files directly:
- WAV
- MP3
- M4A
- FLAC
- OGG
- AAC

---

# Praat Integration

## TextGrid Export

Enable:

text Phonetic Analysis → Export Praat TextGrid 

Two alignment modes are available:

| Model | Alignment Type | Speed | Best Use |
|---|---|---|---|
| Parakeet-MLX | Sentence-level | Fast | General transcription |
| WhisperX | Word-level | Slower | Acoustic phonetics |

---

## Opening in Praat

1. Open Praat
2. Open the audio file
3. Open the .TextGrid
4. Select both objects
5. Click:

text View & Edit 

You can then:
- inspect boundaries
- search words
- measure formants
- run Praat scripts
- export acoustic data

---

# Recommended Research Workflow

## For phonetic analysis

Recommended pipeline:

text Audio → WhisperX → TextGrid → Praat → Formant extraction 

The application handles:
- downloading
- transcription
- alignment
- TextGrid generation

Praat handles:
- acoustic measurements
- F1/F2 extraction
- scripting
- plotting
- CSV export

---

# Output Structure

## URL / Profile Mode

text Transcription Lab/ ├── users/ │   └── @username/ │       ├── audio/ │       └── transcripts/ 

## Upload Mode

text Transcription Lab/ └── uploaded/     └── transcripts/ 

---

# Disk Usage

Large ML models can consume significant storage.

## Common locations

### WhisperX / HuggingFace cache

text ~/.cache/huggingface/hub/ 

### Python packages

text /opt/homebrew/lib/python3.x/site-packages/ 

---

## Removing WhisperX later

bash pip3 uninstall whisperx faster-whisper torch torchaudio 

You may also delete:

text ~/.cache/huggingface/ 

to remove cached models.

---

# Updating yt-dlp

TikTok frequently changes APIs.

If downloads stop working:

bash pip3 install -U yt-dlp 

---

# Known Notes

## macOS FFmpeg warning

You may see messages like:

text objc: Class AVFFrameReceiver is implemented in both ... 

This is caused by duplicate FFmpeg-linked libraries and is usually harmless.

---

## pywebview deprecation warning

text FOLDER_DIALOG is deprecated 

Replace:

python webview.FOLDER_DIALOG 

with:

python webview.FileDialog.FOLDER 

in future versions.

---

# Technology Stack

- Python
- pywebview
- yt-dlp
- FFmpeg
- Parakeet-MLX
- WhisperX
- Torch
- Silero VAD
- Praat
- MLX

---

# Intended Use Cases

- sociophonetics
- vowel analysis
- dialect corpora
- TikTok linguistic research
- speech corpora construction
- automatic transcript generation
- acoustic phonetics
- formant measurement pipelines

---

# License

MIT License

---

# Acknowledgements

This project relies on:
- yt-dlp
- OpenAI Whisper ecosystem
- WhisperX
- Parakeet-MLX
- Praat
- pywebview
- FFmpeg
- HuggingFace
- PyTorch