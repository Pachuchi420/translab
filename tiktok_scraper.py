#!/usr/bin/env python3
"""
Audio Transcription Lab
pywebview desktop app — real WebKit UI, Python backend.
"""

import webview
import threading
import subprocess
import sys
import os
import re
import json
import tempfile
from pathlib import Path
from typing import List
from importlib.util import find_spec

# ── Backend helpers ────────────────────────────────────────────────────────────

def is_tiktok_url(url: str) -> bool:
    return bool(re.search(r"tiktok\.com|vm\.tiktok\.com|vt\.tiktok\.com", url.strip()))

def is_web_url(url: str) -> bool:
    return bool(re.match(r"https?://", url.strip()))

def parse_urls(raw: str) -> list[str]:
    seen, out = set(), []
    for line in raw.splitlines():
        url = line.strip().rstrip(",")
        if url and is_web_url(url) and url not in seen:
            seen.add(url)
            out.append(url)
    return out

def normalize_word(w: str) -> str:
    return re.sub(r"[^a-z']", "", w.lower())

def get_audio_duration(audio_path: str) -> float:
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", audio_path],
            capture_output=True, text=True, timeout=15)
        return float(r.stdout.strip())
    except Exception:
        return 0.0

def vad_speech_ratio(audio_path: str) -> float:
    try:
        import torch, torchaudio
        model, utils = torch.hub.load(
            repo_or_dir="snakers4/silero-vad", model="silero_vad",
            force_reload=False, onnx=False, verbose=False)
        (get_speech_timestamps, _, read_audio, *_) = utils
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_path = tmp.name
        subprocess.run(["ffmpeg", "-y", "-i", audio_path,
                        "-ar", "16000", "-ac", "1", tmp_path],
                       capture_output=True, check=True, timeout=60)
        wav = read_audio(tmp_path, sampling_rate=16000)
        ts  = get_speech_timestamps(wav, model, sampling_rate=16000)
        os.unlink(tmp_path)
        if not ts:
            return 0.0
        speech = sum(t["end"] - t["start"] for t in ts)
        return speech / wav.shape[0] if wav.shape[0] > 0 else 0.0
    except Exception:
        return 1.0

def generate_textgrid(audio_path: str, word_timestamps: list[dict], out_path: Path):
    duration = get_audio_duration(audio_path)
    if duration <= 0.0 and word_timestamps:
        duration = word_timestamps[-1]["end"] + 0.1
    intervals, prev_end = [], 0.0
    for w in word_timestamps:
        t0 = max(prev_end, float(w["start"]))
        t1 = max(t0 + 0.001, float(w["end"]))
        if t0 > prev_end + 0.001:
            intervals.append((prev_end, t0, ""))
        intervals.append((t0, t1, w["word"]))
        prev_end = t1
    if prev_end < duration - 0.001:
        intervals.append((prev_end, duration, ""))
    if not intervals:
        intervals = [(0.0, max(duration, 0.001), "")]
    lines = [
        'File type = "ooTextFile"', 'Object class = "TextGrid"', "",
        "xmin = 0", f"xmax = {duration:.6f}", "tiers? <exists>",
        "size = 1", "item []:", "    item [1]:",
        '        class = "IntervalTier"', '        name = "words"',
        "        xmin = 0", f"        xmax = {duration:.6f}",
        f"        intervals: size = {len(intervals)}",
    ]
    for i, (xmin, xmax, text) in enumerate(intervals, 1):
        lines += [
            f"        intervals [{i}]:",
            f"            xmin = {xmin:.6f}",
            f"            xmax = {xmax:.6f}",
            f'            text = "{text.strip().replace(chr(34), chr(34)*2)}"',
        ]
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

def whisperx_installed() -> bool:
    try:
        import importlib.util
        spec = importlib.util.find_spec("whisperx")
        print("WHISPERX SPEC:", spec)
        return spec is not None
    except Exception as e:
        print("WHISPERX CHECK ERROR:", e)
        return False

def whisperx_cache_dir() -> str:
    return str(Path.home() / ".cache" / "huggingface" / "hub")

def whisperx_packages_dir() -> str:
    import site
    dirs = site.getsitepackages()
    return dirs[0] if dirs else "unknown"


# ── JS API exposed to the frontend ────────────────────────────────────────────

class API:
    def __init__(self):
        self.is_running    = False
        self._upload_files = []

    def _win(self):
        return webview.windows[0]

    def _js(self, code: str):
        try:
            self._win().evaluate_js(code)
        except Exception:
            pass

    def _log(self, msg: str, tag: str = "normal"):
        safe = (msg.replace("\\", "\\\\")
                   .replace("`", "\\`")
                   .replace("</", "<\\/"))
        self._js(f"appendLog(`{safe}`, `{tag}`)")

    def _progress(self, value: float, label: str = ""):
        safe_label = label.replace("`", "\\`")
        self._js(f"setProgress({value:.3f}, `{safe_label}`)")

    # ── File dialogs ───────────────────────────────────────────────────────────

    def open_file_dialog(self):
        result = self._win().create_file_dialog(
            webview.OPEN_DIALOG,
            allow_multiple=True,
            file_types=("Audio Files (*.wav;*.mp3;*.m4a;*.flac;*.ogg;*.aac;*.opus)", "All files (*.*)")
        )
        if result:
            self._upload_files = list(result)
            names = [Path(p).name for p in self._upload_files]
            return {"files": self._upload_files, "names": names}
        return {"files": [], "names": []}

    def open_folder_dialog(self):
        result = self._win().create_file_dialog(webview.FOLDER_DIALOG)
        return result[0] if result else None

    def clear_files(self):
        self._upload_files = []
        return True

    # ── WhisperX install check & install ──────────────────────────────────────

    def check_whisperx(self):
        installed = whisperx_installed()
        return {
            "installed": installed,
            "packages_dir": whisperx_packages_dir(),
            "cache_dir": whisperx_cache_dir(),
        }

    def install_whisperx(self):
        if self.is_running:
            return {"error": "Cannot install while processing is running."}
        threading.Thread(target=self._do_install_whisperx, daemon=True).start()
        return {"ok": True}

    def _run_pip_live(self, args: list[str]) -> bool:
      cmd = [sys.executable, "-m", "pip"] + args
      self._log("  $ " + " ".join(cmd), "info")

      process = subprocess.Popen(
          cmd,
          stdout=subprocess.PIPE,
          stderr=subprocess.STDOUT,
          text=True,
          bufsize=1,
          universal_newlines=True,
      )

      if process.stdout is None:
            self._log("  Could not capture pip output.", "err")
            process.wait()
            return process.returncode == 0
      
      for line in process.stdout:
          line = line.rstrip()
          if line:
              self._log("  " + line, "normal")

      process.wait()
      return process.returncode == 0


    def _do_install_whisperx(self):
      self._log("Installing WhisperX — showing live pip output…", "info")
      self._log(f"  Packages → {whisperx_packages_dir()}", "info")

      commands = [
          ["install", "torch", "torchaudio", "--break-system-packages"],
          ["install", "faster-whisper", "--break-system-packages"],
          ["install", "whisperx", "--break-system-packages"],
      ]

      for args in commands:
          ok = self._run_pip_live(args)
          if not ok:
              self._log("  Install failed.", "err")
              self._js("onInstallDone(false)")
              return

      self._log("WhisperX installed successfully.", "ok")
      self._log(f"  Models will cache to: {whisperx_cache_dir()}", "info")
      self._log(
          "  To uninstall later: pip uninstall whisperx faster-whisper torch torchaudio",
          "info"
      )
      self._js("onInstallDone(true)")
    # ── Main entry ─────────────────────────────────────────────────────────────

    def start_processing(self, config: dict):
        if self.is_running:
            return {"error": "Already running"}
        self.is_running = True
        threading.Thread(target=self._pipeline, args=(config,), daemon=True).start()
        return {"ok": True}

    # ── Pipeline dispatcher ────────────────────────────────────────────────────

    def _pipeline(self, cfg: dict):
        try:
            mode = cfg.get("mode", "videos")
            if mode == "upload":
                self._run_upload(cfg)
            elif mode == "profile":
                self._run_profile(cfg)
            else:
                self._run_urls(cfg)
        except Exception as e:
            self._log(f"Unexpected error: {e}", "err")
        finally:
            self.is_running = False
            self._js("onDone()")

    # ── URL pipeline ───────────────────────────────────────────────────────────

    def _run_urls(self, cfg: dict):
        raw  = cfg.get("urls", "")
        urls = parse_urls(raw)
        if not urls:
            self._log("No valid URLs found.", "err")
            return
        self._scrape(urls, cfg)

    def _run_profile(self, cfg: dict):
        url = cfg.get("profile_url", "").strip()
        if not url or url == "https://www.tiktok.com/@username":
            self._log("No profile URL provided.", "err")
            return
        m  = re.search(r"tiktok\.com/@([^/?]+)", url)
        un = m.group(1) if m else "?"
        self._log(f"Profile mode: @{un}", "info")
        self._log("Fetching video list…", "info")
        try:
            r = subprocess.run(
                [sys.executable, "-m", "yt_dlp",
                 "--flat-playlist", "--print", "url", "--no-warnings", url],
                capture_output=True, text=True, timeout=120)
            urls = [l.strip() for l in r.stdout.splitlines()
                    if l.strip() and "tiktok.com" in l]
        except Exception as e:
            self._log(f"Profile fetch error: {e}", "err")
            return
        if not urls:
            self._log("No videos found on profile.", "err")
            return
        self._log(f"Found {len(urls)} video(s).", "ok")
        self._scrape(urls, cfg, username=un)

    def _run_upload(self, cfg: dict):
        if not self._upload_files:
            self._log("No files selected.", "err")
            return
        base      = Path(cfg.get("output_dir", str(Path.home() / "Desktop" / "Transcription Lab")))
        out_root  = base / "uploaded"
        trans_dir = out_root / "transcripts"
        out_root.mkdir(parents=True, exist_ok=True)

        do_trans   = cfg.get("transcribe", True)
        do_tg      = cfg.get("textgrid", False)
        tg_model   = cfg.get("tg_model", "parakeet")  # "parakeet" or "whisperx"
        fmt        = cfg.get("format", "wav")

        if do_trans or do_tg:
            trans_dir.mkdir(parents=True, exist_ok=True)

        files = list(self._upload_files)
        total = len(files)
        ok = fail = 0
        self._log(f"Upload mode · {total} file(s) → {out_root}", "info")

        for i, fpath in enumerate(files, 1):
            self._progress((i - 1) / total, f"File {i} of {total}")
            self._log(f"[{i}/{total}] {Path(fpath).name}", "info")
            ts = None
            if do_trans or do_tg:
                if do_tg and tg_model == "whisperx":
                    ts = self._transcribe_whisperx(fpath, trans_dir)
                else:
                    ts = self._transcribe(fpath, trans_dir, need_timestamps=do_tg)
            if do_tg and ts:
                tg = trans_dir / f"{Path(fpath).stem}.TextGrid"
                try:
                    generate_textgrid(fpath, ts, tg)
                    self._log(f"  TextGrid → {tg.name}", "ok")
                except Exception as e:
                    self._log(f"  TextGrid error: {e}", "err")
            if ts is not None:
                ok += 1
            else:
                fail += 1

        self._progress(1.0, "Complete")
        self._log(f"Done — {ok} transcribed, {fail} failed", "ok")

    # ── Scrape worker ──────────────────────────────────────────────────────────

    def _scrape(self, urls: list[str], cfg: dict, username: str | None = None):
        base = Path(cfg.get("output_dir", str(Path.home() / "Desktop" / "Transcription Lab")))
        if username:
            safe = re.sub(r"[^a-z0-9_\-]", "_", username.lower())
            out_root = base / "users" / f"@{safe}"
        else:
            out_root = base / "individual"

        audio_dir = out_root / "audio"
        trans_dir = out_root / "transcripts"
        audio_dir.mkdir(parents=True, exist_ok=True)
        self._log(f"Output → {out_root}", "info")

        do_trans   = cfg.get("transcribe", True)
        do_tg      = cfg.get("textgrid", False)
        tg_model   = cfg.get("tg_model", "parakeet")
        do_orig    = cfg.get("orig_sound", True)
        do_vad     = cfg.get("vad", False)
        vad_thresh = cfg.get("vad_threshold", 30) / 100.0
        do_wc      = cfg.get("min_words", True)
        min_words  = cfg.get("min_words_count", 20)
        fmt        = cfg.get("format", "wav")
        need_ts    = do_tg

        if do_trans or do_tg:
            trans_dir.mkdir(parents=True, exist_ok=True)

        total   = len(urls)
        ok = fail = skipped = 0

        for i, url in enumerate(urls, 1):
            self._progress((i - 1) / total, f"URL {i} of {total}")
            self._log(f"[{i}/{total}] {url[:90]}", "info")

            if do_orig and is_tiktok_url(url):
                meta = self._fetch_meta(url)
                if meta and not self._is_original(meta):
                    mt = (meta.get("music_info") or {}).get("title", "?")
                    self._log(f"  Skipped — not original sound ({mt})", "skip")
                    skipped += 1
                    continue

            cmd = [
                sys.executable, "-m", "yt_dlp",
                "--extract-audio", "--audio-format", fmt, "--audio-quality", "0",
                "--output", str(audio_dir / "%(uploader)s_%(id)s.%(ext)s"),
                "--no-playlist", "--quiet", "--no-warnings",
                "--print", "after_move:filepath", url,
            ]
            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                if res.returncode != 0:
                    self._log(f"  yt-dlp error: {res.stderr.strip()[:100]}", "err")
                    fail += 1
                    continue

                dp = res.stdout.strip().splitlines()[-1] if res.stdout.strip() else None
                if not dp or not Path(dp).exists():
                    cands = sorted(audio_dir.glob(f"*.{fmt}"), key=os.path.getmtime)
                    dp = str(cands[-1]) if cands else None
                if not dp:
                    self._log("  Could not locate downloaded file.", "err")
                    fail += 1
                    continue

                self._log(f"  Downloaded: {Path(dp).name}", "ok")

                if do_vad:
                    ratio = vad_speech_ratio(dp)
                    pct   = int(ratio * 100)
                    if ratio < vad_thresh:
                        self._log(f"  Skipped — {pct}% speech < {int(vad_thresh*100)}% threshold", "skip")
                        Path(dp).unlink(missing_ok=True)
                        skipped += 1
                        continue
                    self._log(f"  VAD: {pct}% speech ✓", "ok")

                ts = None
                if do_trans or do_wc or do_tg:
                    if do_tg and tg_model == "whisperx":
                        ts = self._transcribe_whisperx(dp, trans_dir)
                    else:
                        ts = self._transcribe(dp, trans_dir, need_timestamps=(need_ts or do_wc))

                if do_wc and ts is not None:
                    wc = len(ts)
                    if wc < min_words:
                        self._log(f"  Skipped — {wc} words < {min_words} minimum", "skip")
                        Path(dp).unlink(missing_ok=True)
                        stem = Path(dp).stem
                        for ext in (".txt", ".json"):
                            f = trans_dir / f"{stem}{ext}"
                            if f.exists(): f.unlink()
                        skipped += 1
                        continue

                if do_tg and ts:
                    tg = trans_dir / f"{Path(dp).stem}.TextGrid"
                    try:
                        generate_textgrid(dp, ts, tg)
                        self._log(f"  TextGrid → {tg.name}", "ok")
                    except Exception as e:
                        self._log(f"  TextGrid error: {e}", "err")

                ok += 1

            except subprocess.TimeoutExpired:
                self._log("  Timeout", "err")
                fail += 1
            except Exception as e:
                self._log(f"  Error: {e}", "err")
                fail += 1

        self._progress(1.0, "Complete")
        self._log(
            f"Done — {ok} kept · {skipped} skipped · {fail} failed · {total} total", "ok")

    def _fetch_meta(self, url: str) -> dict:
        try:
            r = subprocess.run(
                [sys.executable, "-m", "yt_dlp",
                 "--dump-json", "--no-warnings", "--quiet", url],
                capture_output=True, text=True, timeout=30)
            if r.returncode == 0 and r.stdout.strip():
                return json.loads(r.stdout.strip().splitlines()[-1])
        except Exception:
            pass
        return {}

    def _is_original(self, meta: dict) -> bool:
        mi = meta.get("music_info", {}) or {}
        if "is_original" in mi:
            return bool(mi["is_original"])
        if (mi.get("author") or "").lower() == (meta.get("uploader") or "").lower():
            return True
        return "original sound" in (mi.get("title") or "").lower() or True

    # ── Parakeet transcription (sentence-level timestamps) ────────────────────

    def _transcribe(self, audio_path: str, trans_dir: Path,
                    need_timestamps: bool = False) -> list[dict] | None:
        stem = Path(audio_path).stem
        self._log("  Transcribing with Parakeet…", "info")
        try:
            r = subprocess.run(
                ["parakeet-mlx", audio_path,
                 "--output-format", "txt", "--output-dir", str(trans_dir)],
                capture_output=True, text=True, timeout=300)
            if r.returncode != 0:
                self._log(f"  Transcription failed: {r.stderr.strip()[:120]}", "err")
                return None

            txt = trans_dir / f"{stem}.txt"
            if not txt.exists():
                self._log("  Transcript file not found.", "err")
                return None

            raw   = txt.read_text(encoding="utf-8").strip()
            words = raw.split()
            self._log(f"  Transcript: {len(words)} words ✓", "ok")

            if need_timestamps:
                r2 = subprocess.run(
                    ["parakeet-mlx", audio_path,
                     "--output-format", "json", "--output-dir", str(trans_dir)],
                    capture_output=True, text=True, timeout=300)
                if r2.returncode == 0:
                    jf = trans_dir / f"{stem}.json"
                    if jf.exists():
                        data = json.loads(jf.read_text(encoding="utf-8"))
                        ts   = self._parse_ts(data)
                        jf.unlink()
                        if ts:
                            self._log(f"  Timestamps: {len(ts)} segments (sentence-level) ✓", "ok")
                            return ts
                return [{"word": w, "start": 0.0, "end": 0.0} for w in words]
            return [{"word": w, "start": 0.0, "end": 0.0} for w in words]

        except FileNotFoundError:
            self._log("  parakeet-mlx not found — run INSTALL.command first.", "err")
            return None
        except subprocess.TimeoutExpired:
            self._log("  Transcription timed out.", "err")
            return None
        except Exception as e:
            self._log(f"  Transcription error: {e}", "err")
            return None

    @staticmethod
    def _parse_ts(data) -> list[dict]:
        words = []
        def ex(obj):
            if isinstance(obj, list):
                for i in obj: ex(i)
            elif isinstance(obj, dict):
                if "word" in obj and "start" in obj and "end" in obj:
                    words.append({"word": obj["word"],
                                  "start": float(obj["start"]),
                                  "end":   float(obj["end"])})
                elif "text" in obj and "start" in obj and "end" in obj:
                    words.append({"word": obj["text"],
                                  "start": float(obj["start"]),
                                  "end":   float(obj["end"])})
                else:
                    for v in obj.values(): ex(v)
        ex(data)
        return words

    # ── WhisperX transcription (word-level timestamps) ────────────────────────

    def _transcribe_whisperx(self, audio_path: str, trans_dir: Path) -> list[dict] | None:
        stem = Path(audio_path).stem
        self._log("  Transcribing with WhisperX (word-level)…", "info")
        try:
            import whisperx

            # convert to 16kHz mono wav for whisperx
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp_path = tmp.name
            subprocess.run(
                ["ffmpeg", "-y", "-i", audio_path, "-ar", "16000", "-ac", "1", tmp_path],
                capture_output=True, check=True, timeout=60)

            device = "cpu"
            try:
                import torch
                if torch.backends.mps.is_available():
                    device = "cpu"  # whisperx alignment is more stable on cpu for MPS macs
            except Exception:
                pass

            self._log("  Loading Whisper tiny model…", "info")
            model = whisperx.load_model("tiny", device, compute_type="int8")
            audio = whisperx.load_audio(tmp_path)
            result = model.transcribe(audio, batch_size=8)
            self._log(f"  Transcribed {len(result.get('segments', []))} segments ✓", "ok")

            # save plain transcript
            full_text = " ".join(s["text"].strip() for s in result.get("segments", []))
            (trans_dir / f"{stem}.txt").write_text(full_text, encoding="utf-8")

            # forced alignment for word-level timestamps
            self._log("  Aligning words…", "info")
            lang = result.get("language", "en")
            align_model, metadata = whisperx.load_align_model(
                language_code=lang, device=device)
            aligned = whisperx.align(
                result["segments"], align_model, metadata, audio, device,
                return_char_alignments=False)

            os.unlink(tmp_path)

            # flatten word-level timestamps
            ts = []
            for seg in aligned.get("segments", []):
                for w in seg.get("words", []):
                    word  = w.get("word", "").strip()
                    start = w.get("start")
                    end   = w.get("end")
                    if word and start is not None and end is not None:
                        ts.append({"word": word, "start": float(start), "end": float(end)})

            if not ts:
                self._log("  Alignment returned no word timestamps.", "err")
                return None

            self._log(f"  Word timestamps: {len(ts)} words ✓", "ok")
            return ts

        except ImportError:
            self._log("  WhisperX not installed — click 'Install WhisperX' first.", "err")
            return None
        except Exception as e:
            self._log(f"  WhisperX error: {e}", "err")
            return None


# ── HTML / CSS / JS frontend ───────────────────────────────────────────────────

HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Audio Transcription Lab</title>
<style>
*,*::before,*::after{box-sizing:border-box;margin:0;padding:0}
html{height:100%}
body{
  height:100%;
  font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Inter","Segoe UI",sans-serif;
  font-size:14px;
  background:#0F172A;
  color:#0F172A;
  -webkit-font-smoothing:antialiased;
}
.app{display:flex;height:100vh;overflow:hidden}

/* ── Sidebar ── */
.sidebar{width:220px;min-width:220px;flex-shrink:0;background:#0F172A;display:flex;flex-direction:column;overflow:hidden}
.sidebar-logo{display:flex;align-items:center;gap:10px;padding:22px 20px 18px;border-bottom:1px solid rgba(255,255,255,0.07);flex-shrink:0}
.logo-icon{font-size:22px;line-height:1}
.logo-text{font-size:15px;font-weight:700;color:#F8FAFC;letter-spacing:-0.01em}
.nav-section{font-size:10px;font-weight:600;letter-spacing:0.08em;text-transform:uppercase;color:#475569;padding:18px 20px 6px;flex-shrink:0}
.nav-btn{display:flex;align-items:center;gap:10px;padding:10px 12px 10px 20px;margin:1px 8px;border-radius:8px;cursor:pointer;color:#94A3B8;font-size:13px;font-weight:500;transition:background 0.14s,color 0.14s;border:none;background:transparent;width:calc(100% - 16px);text-align:left}
.nav-btn .icon{font-size:15px;width:20px;text-align:center;opacity:.65;transition:opacity 0.14s}
.nav-btn:hover{background:rgba(255,255,255,0.06);color:#E2E8F0}
.nav-btn:hover .icon{opacity:1}
.nav-btn.active{background:#312E81;color:#C7D2FE}
.nav-btn.active .icon{opacity:1}
.sidebar-grow{flex:1}
.sidebar-footer{padding:14px 20px;border-top:1px solid rgba(255,255,255,0.07);display:flex;align-items:center;gap:9px;flex-shrink:0}
.status-dot{width:8px;height:8px;border-radius:50%;background:#10B981;flex-shrink:0;transition:background 0.3s}
.status-dot.running{background:#6366F1;animation:pulse 1.4s ease-in-out infinite}
@keyframes pulse{0%,100%{box-shadow:0 0 0 0 rgba(99,102,241,.5)}50%{box-shadow:0 0 0 5px rgba(99,102,241,0)}}
.status-text{font-size:12px;color:#64748B;font-weight:500}

/* ── Content ── */
.content{flex:1;min-width:0;display:flex;flex-direction:column;background:#F1F5F9;overflow:hidden}
.page-header{background:#FFFFFF;border-bottom:1px solid #E2E8F0;padding:16px 28px 14px;flex-shrink:0}
.page-header h1{font-size:18px;font-weight:700;color:#0F172A;letter-spacing:-.02em;line-height:1.2}
.page-header p{font-size:12.5px;color:#64748B;margin-top:3px}

.scroll-area{flex:1;overflow-y:auto;overflow-x:hidden;padding:20px 24px 40px}
.scroll-area::-webkit-scrollbar{width:6px}
.scroll-area::-webkit-scrollbar-track{background:transparent}
.scroll-area::-webkit-scrollbar-thumb{background:#CBD5E1;border-radius:3px}

/* ── Cards ── */
.card{background:#FFFFFF;border-radius:14px;border:1px solid #E2E8F0;box-shadow:0 1px 3px rgba(15,23,42,.06),0 1px 2px rgba(15,23,42,.04);margin-bottom:14px}
.card-head{display:flex;align-items:center;gap:8px;padding:16px 22px 0}
.card-title{font-size:13px;font-weight:700;color:#0F172A;letter-spacing:-.01em}
.card-subtitle{font-size:12px;color:#94A3B8;margin-left:4px}
.card-rule{height:1px;background:#F1F5F9;margin:14px 0 0}
.card-body{padding:14px 22px 18px}

.panel{display:none}
.panel.active{display:block}

/* ── Inputs ── */
.url-area{width:100%;min-height:150px;height:150px;resize:vertical;border:1.5px solid #E2E8F0;border-radius:10px;padding:12px 14px;font-family:"Menlo","Monaco","Courier New",monospace;font-size:12.5px;line-height:1.65;color:#334155;background:#FAFAFA;outline:none;transition:border-color .15s,box-shadow .15s,background .15s;display:block}
.url-area:focus{border-color:#818CF8;box-shadow:0 0 0 3px rgba(99,102,241,.12);background:#FFFFFF}
.url-area.ph{color:#94A3B8}
.profile-input{width:100%;border:1.5px solid #E2E8F0;border-radius:10px;padding:12px 14px;font-family:"Menlo","Monaco",monospace;font-size:13px;color:#334155;background:#FAFAFA;outline:none;transition:border-color .15s,box-shadow .15s,background .15s;display:block}
.profile-input:focus{border-color:#818CF8;box-shadow:0 0 0 3px rgba(99,102,241,.12);background:#FFFFFF}
.profile-input.ph{color:#94A3B8}

/* ── Drop zone ── */
.drop-zone{border:2px dashed #C7D2FE;border-radius:12px;background:#EEF2FF;padding:28px 20px;text-align:center;cursor:pointer;transition:border-color .2s,background .2s;margin-bottom:12px}
.drop-zone:hover{border-color:#818CF8;background:#E0E7FF}
.dz-icon{font-size:30px;margin-bottom:8px}
.dz-title{font-size:14px;font-weight:600;color:#4F46E5;margin-bottom:4px}
.dz-sub{font-size:11.5px;color:#818CF8;letter-spacing:.03em}
.dz-actions{display:flex;gap:8px;justify-content:center;margin-top:14px}
.file-list{border:1px solid #E2E8F0;border-radius:10px;background:#F8FAFC;min-height:58px;max-height:120px;overflow-y:auto;padding:10px 14px;font-family:"Menlo",monospace;font-size:12px;color:#475569;line-height:1.75}
.file-item::before{content:"· ";color:#818CF8}
.file-empty{color:#94A3B8;font-style:italic}

/* ── Toggle rows ── */
.t-row{display:flex;align-items:flex-start;justify-content:space-between;padding:12px 0;gap:16px}
.t-label{flex:1;min-width:0}
.t-label-text{font-size:13.5px;font-weight:500;color:#1E293B;line-height:1.3}
.t-label-sub{font-size:11.5px;color:#94A3B8;margin-top:2px;line-height:1.4}
.toggle{position:relative;width:44px;height:26px;flex-shrink:0;margin-top:1px}
.toggle input{opacity:0;width:0;height:0;position:absolute}
.toggle-track{position:absolute;inset:0;background:#CBD5E1;border-radius:13px;cursor:pointer;transition:background .2s ease}
.toggle-thumb{position:absolute;top:3px;left:3px;width:20px;height:20px;background:#fff;border-radius:50%;transition:transform .22s cubic-bezier(.4,0,.2,1);box-shadow:0 1px 4px rgba(0,0,0,.22)}
.toggle input:checked+.toggle-track{background:#6366F1}
.toggle input:checked+.toggle-track .toggle-thumb{transform:translateX(18px)}
.t-rule{height:1px;background:#F8FAFC;margin:2px 0}

/* ── Sliders ── */
.slider-group{padding:2px 0 10px;display:none}
.slider-group.visible{display:block}
.slider-row{display:flex;align-items:center;gap:12px}
.slider-lbl{font-size:12px;color:#94A3B8;white-space:nowrap;min-width:120px}
.slider-val{font-size:12px;font-weight:700;color:#6366F1;min-width:36px;text-align:right}
input[type=range]{-webkit-appearance:none;appearance:none;flex:1;height:5px;border-radius:3px;background:#E2E8F0;outline:none;cursor:pointer}
input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:20px;height:20px;border-radius:50%;background:#6366F1;cursor:pointer;box-shadow:0 0 0 2px #fff,0 1px 4px rgba(99,102,241,.4);transition:box-shadow .15s,transform .1s}
input[type=range]::-webkit-slider-thumb:hover{box-shadow:0 0 0 2px #fff,0 0 0 5px rgba(99,102,241,.18),0 1px 4px rgba(99,102,241,.4)}
input[type=range]::-webkit-slider-thumb:active{transform:scale(1.12)}

/* ── Segmented controls ── */
.fmt-row{display:flex;align-items:center;justify-content:space-between;padding:12px 0}
.fmt-label{font-size:13.5px;font-weight:500;color:#1E293B}
.fmt-group{display:flex;border:1.5px solid #E2E8F0;border-radius:9px;overflow:hidden}
.fmt-btn{padding:7px 20px;font-size:12px;font-weight:600;letter-spacing:.03em;cursor:pointer;border:none;background:#fff;color:#64748B;transition:background .14s,color .14s;border-right:1.5px solid #E2E8F0}
.fmt-btn:last-child{border-right:none}
.fmt-btn:hover{background:#F8FAFC;color:#334155}
.fmt-btn.on{background:#EEF2FF;color:#4F46E5}

/* ── Info / warning badges ── */
.info-badge{background:#EEF2FF;border:1px solid #C7D2FE;border-radius:10px;padding:12px 16px;margin-top:8px;font-size:12px;color:#4338CA;line-height:1.6}
.info-badge strong{display:block;font-size:12.5px;margin-bottom:4px;color:#3730A3}
.warn-badge{background:#FFF7ED;border:1px solid #FED7AA;border-radius:10px;padding:12px 16px;margin-top:8px;font-size:12px;color:#9A3412;line-height:1.6}
.warn-badge strong{display:block;font-size:12.5px;margin-bottom:4px;color:#7C2D12}
.path-badge{background:#F8FAFC;border:1px solid #E2E8F0;border-radius:8px;padding:9px 13px;margin-top:6px;font-family:"Menlo",monospace;font-size:11px;color:#64748B;line-height:1.7}

/* ── Model selector ── */
.model-selector{margin-top:12px;padding-top:14px;border-top:1px solid #F1F5F9}
.model-row{display:flex;gap:10px;margin-top:10px}
.model-card{flex:1;border:1.5px solid #E2E8F0;border-radius:10px;padding:12px 14px;cursor:pointer;transition:border-color .15s,background .15s;background:#FAFAFA}
.model-card:hover{background:#F1F5F9}
.model-card.selected{border-color:#6366F1;background:#EEF2FF}
.model-card-title{font-size:13px;font-weight:700;color:#1E293B;margin-bottom:3px}
.model-card.selected .model-card-title{color:#4338CA}
.model-card-sub{font-size:11px;color:#94A3B8;line-height:1.5}
.model-card.selected .model-card-sub{color:#6366F1}
.model-badge{display:inline-block;font-size:10px;font-weight:700;letter-spacing:.04em;padding:2px 7px;border-radius:4px;margin-bottom:6px}
.badge-green{background:#DCFCE7;color:#166534}
.badge-blue{background:#DBEAFE;color:#1E40AF}

/* ── Output dir ── */
.dir-row{display:flex;align-items:center;gap:10px}
.dir-path{flex:1;min-width:0;background:#F8FAFC;border:1.5px solid #E2E8F0;border-radius:8px;padding:9px 13px;font-family:"Menlo",monospace;font-size:11.5px;color:#64748B;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}

/* ── Buttons ── */
.btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;border:none;border-radius:9px;font-size:13px;font-weight:600;cursor:pointer;transition:all .15s ease;padding:9px 18px;white-space:nowrap;user-select:none;-webkit-user-select:none}
.btn:active{transform:scale(.97)}
.btn-primary{background:#6366F1;color:#fff;box-shadow:0 1px 3px rgba(99,102,241,.35)}
.btn-primary:hover{background:#4F46E5;box-shadow:0 3px 10px rgba(99,102,241,.4)}
.btn-warning{background:#F97316;color:#fff;box-shadow:0 1px 3px rgba(249,115,22,.35)}
.btn-warning:hover{background:#EA580C}
.btn-ghost{background:transparent;color:#64748B;border:1.5px solid #E2E8F0}
.btn-ghost:hover{background:#F8FAFC;color:#334155;border-color:#CBD5E1}
.btn-sm{padding:6px 14px;font-size:12px;border-radius:7px}
.btn:disabled{opacity:.5;cursor:not-allowed;transform:none}

/* ── Run button ── */
.run-btn{display:flex;align-items:center;justify-content:center;gap:10px;width:100%;padding:16px 24px;border:none;border-radius:14px;background:linear-gradient(135deg,#6366F1 0%,#4338CA 100%);color:#fff;font-size:15px;font-weight:700;letter-spacing:-.01em;cursor:pointer;margin-bottom:14px;transition:transform .2s cubic-bezier(.34,1.56,.64,1),box-shadow .2s cubic-bezier(.34,1.56,.64,1);box-shadow:0 4px 16px rgba(99,102,241,.45),0 1px 3px rgba(0,0,0,.1);user-select:none;-webkit-user-select:none}
.run-btn:hover{transform:translateY(-2px);box-shadow:0 8px 28px rgba(99,102,241,.55),0 2px 5px rgba(0,0,0,.1)}
.run-btn:active{transform:scale(.98);box-shadow:0 2px 8px rgba(99,102,241,.4);transition-duration:.08s}
.run-btn:disabled{background:linear-gradient(135deg,#94A3B8,#64748B);box-shadow:none;cursor:not-allowed;transform:none}
.run-icon{font-size:14px}

/* ── Progress ── */
.progress-wrap{display:none;margin-bottom:14px}
.prog-meta{display:flex;justify-content:space-between;margin-bottom:7px}
.prog-lbl{font-size:12px;color:#94A3B8}
.prog-pct{font-size:12px;font-weight:700;color:#6366F1}
.prog-track{height:6px;background:#E2E8F0;border-radius:3px;overflow:hidden}
.prog-fill{height:100%;border-radius:3px;width:0%;background:linear-gradient(90deg,#818CF8,#6366F1);transition:width .35s cubic-bezier(.4,0,.2,1)}

/* ── Log ── */
.log-card{overflow:hidden}
.log-head{display:flex;align-items:center;justify-content:space-between;padding:14px 22px 12px}
.log-body{background:#0D1117;border-radius:0 0 14px 14px;padding:12px 16px;min-height:180px;max-height:280px;overflow-y:auto;font-family:"Menlo","Monaco","Courier New",monospace;font-size:11.5px;line-height:1.75}
.log-body::-webkit-scrollbar{width:5px}
.log-body::-webkit-scrollbar-track{background:transparent}
.log-body::-webkit-scrollbar-thumb{background:#30363D;border-radius:3px}
.log-entry{animation:fadeIn .15s ease}
@keyframes fadeIn{from{opacity:0;transform:translateY(2px)}to{opacity:1;transform:none}}
.log-ts{color:#30363D}
.l-ok{color:#3FB950}
.l-err{color:#F85149}
.l-skip{color:#D29922}
.l-info{color:#58A6FF}
.l-normal{color:#8B949E}
.l-empty{color:#30363D;font-style:italic}
</style>
</head>
<body>
<div class="app">

<!-- Sidebar -->
<aside class="sidebar">
  <div class="sidebar-logo">
    <span class="logo-icon">🎙</span>
    <span class="logo-text">Trans Lab</span>
  </div>
  <div class="nav-section">Input source</div>
  <button class="nav-btn active" id="nav-videos" onclick="switchMode('videos')">
    <span class="icon">🎬</span> Videos &amp; URLs
  </button>
  <button class="nav-btn" id="nav-profile" onclick="switchMode('profile')">
    <span class="icon">👤</span> TikTok Profile
  </button>
  <button class="nav-btn" id="nav-upload" onclick="switchMode('upload')">
    <span class="icon">📂</span> Upload Files
  </button>
  <div class="sidebar-grow"></div>
  <div class="sidebar-footer">
    <div class="status-dot" id="statusDot"></div>
    <span class="status-text" id="statusLabel">Idle</span>
  </div>
</aside>

<!-- Content -->
<div class="content">
  <div class="page-header">
    <h1 id="pageTitle">Videos &amp; URLs</h1>
    <p id="pageSub">Download and transcribe from TikTok or YouTube</p>
  </div>

  <div class="scroll-area" id="scrollArea">

    <!-- Source: Videos -->
    <div class="card panel active" id="panel-videos">
      <div class="card-head"><span class="card-title">URLs</span></div>
      <div class="card-rule"></div>
      <div class="card-body">
        <p style="font-size:12px;color:#94A3B8;margin-bottom:10px">Paste TikTok or YouTube links, one per line.</p>
        <textarea class="url-area ph" id="urlBox" onfocus="clearPh()" onblur="restorePh()">https://www.tiktok.com/@user/video/123456789
https://vm.tiktok.com/ABCDEF/
https://www.youtube.com/watch?v=XXXXXXXXXXX</textarea>
      </div>
    </div>

    <!-- Source: Profile -->
    <div class="card panel" id="panel-profile">
      <div class="card-head"><span class="card-title">TikTok Profile</span></div>
      <div class="card-rule"></div>
      <div class="card-body">
        <p style="font-size:12px;color:#94A3B8;margin-bottom:10px">Paste a @username profile URL. All videos will be fetched automatically.</p>
        <input class="profile-input ph" type="text" id="profileEntry"
          value="https://www.tiktok.com/@username"
          onfocus="profFocusIn()" onblur="profFocusOut()" />
      </div>
    </div>

    <!-- Source: Upload -->
    <div class="card panel" id="panel-upload">
      <div class="card-head"><span class="card-title">Local Audio Files</span></div>
      <div class="card-rule"></div>
      <div class="card-body">
        <div class="drop-zone" onclick="addFiles()">
          <div class="dz-icon">📂</div>
          <div class="dz-title">Browse and add audio files</div>
          <div class="dz-sub">WAV · MP3 · M4A · FLAC · OGG · AAC</div>
          <div class="dz-actions" onclick="event.stopPropagation()">
            <button class="btn btn-primary btn-sm" onclick="addFiles()">Add Files</button>
            <button class="btn btn-ghost btn-sm" onclick="clearFiles()">Clear</button>
          </div>
        </div>
        <div class="file-list" id="fileList">
          <span class="file-empty">No files selected yet.</span>
        </div>
      </div>
    </div>

    <!-- Transcription -->
    <div class="card">
      <div class="card-head"><span class="card-title">Transcription</span></div>
      <div class="card-rule"></div>
      <div class="card-body">
        <div class="t-row">
          <div class="t-label">
            <div class="t-label-text">Transcribe with Parakeet-MLX</div>
            <div class="t-label-sub">Apple Silicon · runs locally · no data leaves your machine</div>
          </div>
          <label class="toggle">
            <input type="checkbox" id="transcribeToggle" checked>
            <div class="toggle-track"><div class="toggle-thumb"></div></div>
          </label>
        </div>
        <div class="t-rule"></div>
        <div class="fmt-row">
          <span class="fmt-label">Audio format</span>
          <div class="fmt-group">
            <button class="fmt-btn" onclick="setFmt('mp3')">MP3</button>
            <button class="fmt-btn" onclick="setFmt('m4a')">M4A</button>
            <button class="fmt-btn on" onclick="setFmt('wav')">WAV</button>
          </div>
        </div>
      </div>
    </div>

    <!-- Audio Filters -->
    <div class="card" id="filtersCard">
      <div class="card-head">
        <span class="card-title">Audio Filters</span>
        <span class="card-subtitle">TikTok only</span>
      </div>
      <div class="card-rule"></div>
      <div class="card-body">
        <div class="t-row">
          <div class="t-label">
            <div class="t-label-text">Original sound only</div>
            <div class="t-label-sub">Skip videos using songs or trending sounds — uses TikTok metadata</div>
          </div>
          <label class="toggle">
            <input type="checkbox" id="origSoundToggle" checked>
            <div class="toggle-track"><div class="toggle-thumb"></div></div>
          </label>
        </div>
        <div class="t-rule"></div>
        <div class="t-row">
          <div class="t-label">
            <div class="t-label-text">VAD speech filter</div>
            <div class="t-label-sub">Skip if speech ratio is below threshold · requires silero-vad</div>
          </div>
          <label class="toggle">
            <input type="checkbox" id="vadToggle" onchange="showSlider('vadGroup',this)">
            <div class="toggle-track"><div class="toggle-thumb"></div></div>
          </label>
        </div>
        <div class="slider-group" id="vadGroup">
          <div class="slider-row">
            <span class="slider-lbl">Speech threshold</span>
            <input type="range" id="vadSlider" min="5" max="80" value="30"
              oninput="document.getElementById('vadVal').textContent=this.value+'%'">
            <span class="slider-val" id="vadVal">30%</span>
          </div>
        </div>
        <div class="t-rule"></div>
        <div class="t-row">
          <div class="t-label">
            <div class="t-label-text">Minimum word count</div>
            <div class="t-label-sub">Discard if fewer than N words — catches songs and reaction clips</div>
          </div>
          <label class="toggle">
            <input type="checkbox" id="minWordsToggle" checked onchange="showSlider('wcGroup',this)">
            <div class="toggle-track"><div class="toggle-thumb"></div></div>
          </label>
        </div>
        <div class="slider-group visible" id="wcGroup">
          <div class="slider-row">
            <span class="slider-lbl">Minimum words</span>
            <input type="range" id="minWordsSlider" min="5" max="150" value="20"
              oninput="document.getElementById('wcVal').textContent=this.value">
            <span class="slider-val" id="wcVal">20</span>
          </div>
        </div>
      </div>
    </div>

    <!-- Phonetic Analysis -->
    <div class="card">
      <div class="card-head"><span class="card-title">Phonetic Analysis</span></div>
      <div class="card-rule"></div>
      <div class="card-body">

        <div class="t-row">
          <div class="t-label">
            <div class="t-label-text">Export Praat TextGrid</div>
            <div class="t-label-sub">Timestamps for formant analysis — word-level with WhisperX, sentence-level with Parakeet</div>
          </div>
          <label class="toggle">
            <input type="checkbox" id="textgridToggle" onchange="onTgToggle()">
            <div class="toggle-track"><div class="toggle-thumb"></div></div>
          </label>
        </div>

        <!-- Model selector — shown when TextGrid is on -->
        <div id="tgModelSection" style="display:none">

          <div class="info-badge">
            <strong>How it works with Praat</strong>
            The <code>.TextGrid</code> file's <em>words</em> tier marks each token's start ↔ end time.
            Open the audio + TextGrid in Praat and run a formant script to measure F1/F2 at midpoint
            automatically — ideal for studying prelateral mergers (e.g. <em>feel</em> vs <em>fill</em> vs <em>fall</em>).
          </div>

          <div class="model-selector">
            <div class="t-label-text" style="margin-bottom:4px">TextGrid model</div>
            <div class="t-label-sub" style="margin-bottom:10px">Choose how timestamps are generated</div>
            <div class="model-row">

              <div class="model-card selected" id="modelCardParakeet" onclick="selectTgModel('parakeet')">
                <div class="model-badge badge-green">INSTALLED</div>
                <div class="model-card-title">Parakeet-MLX</div>
                <div class="model-card-sub">Sentence-level · fast · Apple Silicon native · already on your machine</div>
              </div>

              <div class="model-card" id="modelCardWhisperx" onclick="selectTgModel('whisperx')">
                <div class="model-badge badge-blue" id="wxBadge">~2.5 GB</div>
                <div class="model-card-title">WhisperX</div>
                <div class="model-card-sub">Word-level · required for per-word formant analysis in Praat</div>
              </div>

            </div>

            <!-- WhisperX install panel -->
            <div id="wxInstallPanel" style="display:none;margin-top:10px">
              <div class="warn-badge" id="wxNotInstalledBadge">
                <strong>WhisperX not installed</strong>
                Installs torch, faster-whisper, and whisperx (~2.5 GB total).
                Models cache to <code>~/.cache/huggingface/hub/</code> and can be deleted later.
              </div>
              <div id="wxInstalledBadge" style="display:none">
                <div class="info-badge">
                  <strong>WhisperX is installed ✓</strong>
                  <span id="wxPathInfo"></span>
                </div>
                <div class="path-badge" id="wxCachePath"></div>
              </div>
              <div style="margin-top:10px;display:flex;gap:8px;align-items:center">
                <button class="btn btn-warning btn-sm" id="wxInstallBtn" onclick="installWhisperX()">
                  ⬇ Install WhisperX
                </button>
                <span style="font-size:11px;color:#94A3B8" id="wxInstallStatus"></span>
              </div>
            </div>

          </div>
        </div>

      </div>
    </div>

    <!-- Output -->
    <div class="card">
      <div class="card-head"><span class="card-title">Output Folder</span></div>
      <div class="card-rule"></div>
      <div class="card-body">
        <div class="dir-row">
          <div class="dir-path" id="outputDirDisplay">~/Desktop/Transcription Lab</div>
          <button class="btn btn-ghost btn-sm" onclick="browseDir()">Browse…</button>
        </div>
      </div>
    </div>

    <!-- Run -->
    <button class="run-btn" id="runBtn" onclick="startProcessing()">
      <span class="run-icon">▶</span> Run
    </button>

    <!-- Progress -->
    <div class="progress-wrap" id="progressWrap">
      <div class="prog-meta">
        <span class="prog-lbl" id="progLbl"></span>
        <span class="prog-pct" id="progPct"></span>
      </div>
      <div class="prog-track"><div class="prog-fill" id="progFill"></div></div>
    </div>

    <!-- Activity Log -->
    <div class="card log-card">
      <div class="log-head">
        <span class="card-title">Activity Log</span>
        <button class="btn btn-ghost btn-sm" onclick="clearLog()">Clear</button>
      </div>
      <div class="log-body" id="logBody">
        <div class="log-entry"><span class="l-empty">Waiting for input…</span></div>
      </div>
    </div>

  </div><!-- /scroll-area -->
</div><!-- /content -->
</div><!-- /app -->

<script>
let currentMode   = 'videos';
let currentFormat = 'wav';
let currentTgModel = 'parakeet';  // 'parakeet' or 'whisperx'
let outputDir     = '~/Desktop/Transcription Lab';
const PH = `https://www.tiktok.com/@user/video/123456789\nhttps://vm.tiktok.com/ABCDEF/\nhttps://www.youtube.com/watch?v=XXXXXXXXXXX`;

// ── Mode switch ───────────────────────────────────────────────────────────────
function switchMode(mode) {
  currentMode = mode;
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
  document.getElementById('nav-' + mode).classList.add('active');
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  document.getElementById('panel-' + mode).classList.add('active');
  const fc = document.getElementById('filtersCard');
  fc.style.display = (mode === 'upload') ? 'none' : '';
  const info = {
    videos:  ['Videos & URLs',  'Download and transcribe from TikTok or YouTube'],
    profile: ['TikTok Profile', 'Bulk-download all videos from a user profile'],
    upload:  ['Upload Files',   'Transcribe local audio files directly'],
  };
  document.getElementById('pageTitle').textContent = info[mode][0];
  document.getElementById('pageSub').textContent   = info[mode][1];
  document.getElementById('scrollArea').scrollTop  = 0;
}

// ── URL placeholder ───────────────────────────────────────────────────────────
function clearPh() {
  const b = document.getElementById('urlBox');
  if (b.classList.contains('ph')) { b.value = ''; b.classList.remove('ph'); }
}
function restorePh() {
  const b = document.getElementById('urlBox');
  if (!b.value.trim()) { b.value = PH; b.classList.add('ph'); }
}
const PROF_PH = 'https://www.tiktok.com/@username';
function profFocusIn() {
  const e = document.getElementById('profileEntry');
  if (e.classList.contains('ph')) { e.value = ''; e.classList.remove('ph'); }
}
function profFocusOut() {
  const e = document.getElementById('profileEntry');
  if (!e.value.trim()) { e.value = PROF_PH; e.classList.add('ph'); }
}

// ── Format ────────────────────────────────────────────────────────────────────
function setFmt(f) {
  currentFormat = f;
  document.querySelectorAll('.fmt-btn').forEach(b => {
    b.classList.toggle('on', b.textContent.toLowerCase() === f);
  });
}

// ── Slider visibility ─────────────────────────────────────────────────────────
function showSlider(id, cb) {
  document.getElementById(id).classList.toggle('visible', cb.checked);
}

// ── TextGrid toggle ───────────────────────────────────────────────────────────
function onTgToggle() {
  const on = document.getElementById('textgridToggle').checked;
  document.getElementById('tgModelSection').style.display = on ? 'block' : 'none';
  if (on) document.getElementById('transcribeToggle').checked = true;
}

// ── Model selector ────────────────────────────────────────────────────────────
function selectTgModel(model) {
  currentTgModel = model;
  document.getElementById('modelCardParakeet').classList.toggle('selected', model === 'parakeet');
  document.getElementById('modelCardWhisperx').classList.toggle('selected', model === 'whisperx');
  const wxPanel = document.getElementById('wxInstallPanel');
  wxPanel.style.display = model === 'whisperx' ? 'block' : 'none';
  if (model === 'whisperx') checkWhisperX();
}

async function checkWhisperX() {
  const result = await window.pywebview.api.check_whisperx();
  const badge  = document.getElementById('wxBadge');
  if (result.installed) {
    badge.textContent = 'INSTALLED';
    badge.className   = 'model-badge badge-green';
    document.getElementById('wxNotInstalledBadge').style.display = 'none';
    document.getElementById('wxInstalledBadge').style.display    = 'block';
    document.getElementById('wxInstallBtn').style.display        = 'none';
    document.getElementById('wxPathInfo').textContent =
      `Packages: ${result.packages_dir}`;
    document.getElementById('wxCachePath').textContent =
      `Model cache: ${result.cache_dir}`;
  } else {
    badge.textContent = '~2.5 GB';
    badge.className   = 'model-badge badge-blue';
    document.getElementById('wxNotInstalledBadge').style.display = 'block';
    document.getElementById('wxInstalledBadge').style.display    = 'none';
    document.getElementById('wxInstallBtn').style.display        = 'inline-flex';
  }
}

async function installWhisperX() {
  document.getElementById('wxInstallBtn').disabled = true;
  document.getElementById('wxInstallStatus').textContent = 'Installing…';
  await window.pywebview.api.install_whisperx();
}

function onInstallDone(success) {
  if (success) {
    document.getElementById('wxInstallStatus').textContent = '';
    checkWhisperX();
  } else {
    document.getElementById('wxInstallBtn').disabled = false;
    document.getElementById('wxInstallStatus').textContent = 'Install failed — check log.';
  }
}

// ── Files ─────────────────────────────────────────────────────────────────────
async function addFiles() {
  const result = await window.pywebview.api.open_file_dialog();
  const list   = document.getElementById('fileList');
  list.innerHTML = '';
  if (result && result.names && result.names.length) {
    result.names.forEach(n => {
      const d = document.createElement('div');
      d.className = 'file-item'; d.textContent = n;
      list.appendChild(d);
    });
  } else {
    list.innerHTML = '<span class="file-empty">No files selected yet.</span>';
  }
}
async function clearFiles() {
  await window.pywebview.api.clear_files();
  document.getElementById('fileList').innerHTML = '<span class="file-empty">No files selected yet.</span>';
}

// ── Output dir ────────────────────────────────────────────────────────────────
async function browseDir() {
  const dir = await window.pywebview.api.open_folder_dialog();
  if (dir) {
    outputDir = dir;
    document.getElementById('outputDirDisplay').textContent = dir;
  }
}

// ── Progress ──────────────────────────────────────────────────────────────────
function setProgress(value, label) {
  const pct = Math.round(value * 100);
  document.getElementById('progFill').style.width = pct + '%';
  document.getElementById('progLbl').textContent  = label;
  document.getElementById('progPct').textContent  = value > 0 ? pct + '%' : '';
  document.getElementById('progressWrap').style.display = value > 0 ? 'block' : 'none';
}

// ── Log ───────────────────────────────────────────────────────────────────────
function appendLog(msg, tag) {
  const body = document.getElementById('logBody');
  if (body.querySelector('.l-empty')) body.innerHTML = '';
  const now = new Date();
  const ts  = [now.getHours(), now.getMinutes(), now.getSeconds()]
               .map(n => String(n).padStart(2,'0')).join(':');
  const d = document.createElement('div');
  d.className = 'log-entry';
  d.innerHTML = `<span class="log-ts">[${ts}]</span> <span class="l-${tag}">${esc(msg)}</span>`;
  body.appendChild(d);
  body.scrollTop = body.scrollHeight;
}
function clearLog() {
  document.getElementById('logBody').innerHTML =
    '<div class="log-entry"><span class="l-empty">Log cleared.</span></div>';
}
function esc(s) {
  return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

// ── Run ───────────────────────────────────────────────────────────────────────
function getConfig() {
  const box = document.getElementById('urlBox');
  const urls = box.classList.contains('ph') ? '' : box.value;
  return {
    mode:            currentMode,
    urls,
    profile_url:     document.getElementById('profileEntry').value,
    output_dir:      outputDir,
    transcribe:      document.getElementById('transcribeToggle').checked,
    format:          currentFormat,
    orig_sound:      document.getElementById('origSoundToggle').checked,
    vad:             document.getElementById('vadToggle').checked,
    vad_threshold:   parseInt(document.getElementById('vadSlider').value),
    min_words:       document.getElementById('minWordsToggle').checked,
    min_words_count: parseInt(document.getElementById('minWordsSlider').value),
    textgrid:        document.getElementById('textgridToggle').checked,
    tg_model:        currentTgModel,
  };
}

async function startProcessing() {
  // Safety check: if WhisperX selected but not installed, warn and stop
  if (document.getElementById('textgridToggle').checked &&
      currentTgModel === 'whisperx') {
    const check = await window.pywebview.api.check_whisperx();
    if (!check.installed) {
      appendLog('WhisperX is not installed — install it first or switch to Parakeet.', 'err');
      return;
    }
  }
  const btn = document.getElementById('runBtn');
  btn.disabled = true;
  btn.innerHTML = '<span class="run-icon">⏳</span> Running…';
  document.getElementById('statusDot').classList.add('running');
  document.getElementById('statusLabel').textContent = 'Running';
  await window.pywebview.api.start_processing(getConfig());
}

function onDone() {
  const btn = document.getElementById('runBtn');
  btn.disabled = false;
  btn.innerHTML = '<span class="run-icon">▶</span> Run';
  document.getElementById('statusDot').classList.remove('running');
  document.getElementById('statusLabel').textContent = 'Idle';
}
</script>
</body>
</html>"""


# ── Entry ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    api = API()
    window = webview.create_window(
        title="Audio Transcription Lab",
        html=HTML,
        js_api=api,
        width=1100,
        height=760,
        min_size=(820, 560),
        background_color="#0F172A",
    )
    webview.start(debug=False)