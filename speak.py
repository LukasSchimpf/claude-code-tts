#!/usr/bin/env python3
"""Lightweight read-aloud for Claude Code replies.

Runs as a Stop hook (no model involvement, no tokens). Speaks the final
assistant message via a local Kokoro server (OpenAI-compatible), falling back
to Windows SAPI through powershell.exe when Kokoro is unreachable.

Usage:
  speak.py hook          # Stop hook: reads hook JSON on stdin
  speak.py on|off|toggle # enable / disable speaking
  speak.py stop          # stop current playback (also used by UserPromptSubmit hook)
  speak.py status
  speak.py say "text"    # speak arbitrary text
"""
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import queue
import urllib.request
from pathlib import Path

HOME = Path(__file__).resolve().parent
CONFIG = HOME / "config.json"
DISABLED = HOME / "disabled"
PIDFILE = HOME / "player.pid"
LOG = HOME / "tts.log"

DEFAULTS = {
    "kokoro_url": "http://127.0.0.1:8880/v1/audio/speech",
    "voice": "af_sky",
    "speed": 1.0,
    "max_chars": 0,          # 0 = no limit
    "code_placeholder": "",  # spoken in place of a code block; "" = skip silently
}


def cfg():
    c = dict(DEFAULTS)
    try:
        c.update(json.loads(CONFIG.read_text()))
    except Exception:
        pass
    return c


def log(msg):
    try:
        with LOG.open("a") as f:
            f.write(msg.rstrip() + "\n")
    except Exception:
        pass


# ---------------------------------------------------------------- text cleanup

def clean(md: str, c: dict) -> str:
    ph = c["code_placeholder"]
    t = re.sub(r"```.*?(```|\Z)", f"\n{ph}\n" if ph else "\n", md, flags=re.S)
    out = []
    for line in t.splitlines():
        s = line.strip()
        if re.fullmatch(r"\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?", s):
            continue                                   # table separator row
        if s.startswith("|"):
            cells = [x.strip() for x in s.strip("|").split("|")]
            s = ", ".join(x for x in cells if x) + "."
        if re.match(r"^#{1,6}\s", s):                  # headings -> pause after
            s = re.sub(r"^#{1,6}\s*", "", s)
            s = s if s[-1:] in ".!?:" else s + "."
        s = re.sub(r"^>\s?", "", s)                    # blockquotes
        s = re.sub(r"^[-*+]\s+", "", s)                # bullets
        if re.fullmatch(r"[-*_]{3,}", s):
            continue                                   # horizontal rule
        out.append(s)
    t = "\n".join(out)
    t = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", t)    # images
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)     # links
    t = re.sub(r"https?://\S+", "a link", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
    t = re.sub(r"__(.+?)__", r"\1", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", t)
    t = t.replace("`", "")
    t = t.replace("→", " to ").replace("—", ", ").replace("–", ", ")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    if c["max_chars"] and len(t) > c["max_chars"]:
        cut = t[: c["max_chars"]]
        cut = cut[: max(cut.rfind(". "), cut.rfind("\n"), len(cut) // 2) + 1]
        t = cut + " ... The rest is on screen."
    return t


def chunks(text: str, limit: int = 400):
    """Split into paragraph/sentence chunks so playback starts quickly."""
    for para in re.split(r"\n\s*\n|\n", text):
        para = para.strip()
        if not para:
            continue
        buf = ""
        for sent in re.split(r"(?<=[.!?:])\s+", para):
            if buf and len(buf) + len(sent) > limit:
                yield buf
                buf = sent
            else:
                buf = f"{buf} {sent}".strip()
        if buf:
            yield buf


# ---------------------------------------------------------------- playback

def kill_previous():
    try:
        pid = int(PIDFILE.read_text())
        if pid != os.getpid():
            os.killpg(pid, signal.SIGTERM)
    except Exception:
        pass
    try:
        PIDFILE.unlink()
    except Exception:
        pass


def kokoro(text: str, c: dict) -> bytes:
    body = json.dumps({
        "model": "kokoro", "input": text, "voice": c["voice"],
        "speed": c["speed"], "response_format": "pcm",
    }).encode()
    req = urllib.request.Request(c["kokoro_url"], data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def play_kokoro(text: str, c: dict):
    q: "queue.Queue[bytes | None]" = queue.Queue(maxsize=2)
    err = []

    def producer():
        try:
            for ch in chunks(text):
                q.put(kokoro(ch, c))
        except Exception as e:
            err.append(e)
        finally:
            q.put(None)

    threading.Thread(target=producer, daemon=True).start()
    first = q.get()
    if first is None:
        raise err[0] if err else RuntimeError("no audio")
    # One continuous raw stream: chunks play back-to-back, never overlap.
    # Small latency keeps WSLg's RDP sink from buffering the whole clip, so
    # killing paplay actually stops the sound.
    p = subprocess.Popen(["paplay", "--raw", "--rate=24000", "--channels=1",
                          "--format=s16le", "--latency-msec=150"],
                         stdin=subprocess.PIPE)
    try:
        pcm = first
        while pcm is not None:
            p.stdin.write(pcm)
            p.stdin.flush()
            pcm = q.get()
        p.stdin.close()
    except BrokenPipeError:
        pass
    p.wait()


def play_sapi(text: str):
    ps = ("Add-Type -AssemblyName System.Speech;"
          "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
          "$s.Speak([Console]::In.ReadToEnd())")
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps],
                   input=text.encode("ascii", "ignore"), check=False)


def player(text_file: str):
    """Detached worker: owns its own process group so `stop` can kill it."""
    kill_previous()
    PIDFILE.write_text(str(os.getpid()))
    c = cfg()
    try:
        text = Path(text_file).read_text()
        os.unlink(text_file)
        try:
            play_kokoro(text, c)
        except Exception as e:
            log(f"kokoro failed ({e}); falling back to SAPI")
            play_sapi(text)
    finally:
        try:
            if PIDFILE.read_text().strip() == str(os.getpid()):
                PIDFILE.unlink()
        except Exception:
            pass


def speak_detached(text: str):
    if not text.strip():
        return
    fd, path = tempfile.mkstemp(prefix="cc-tts-", suffix=".txt")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    subprocess.Popen([sys.executable, __file__, "_play", path],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


# ---------------------------------------------------------------- entry points

def hook():
    try:
        data = json.loads(sys.stdin.read(), strict=False)
    except Exception:
        return
    if DISABLED.exists():
        return
    msg = data.get("last_assistant_message") or ""
    if not msg:
        return
    speak_detached(clean(msg, cfg()))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "hook":
        hook()
    elif cmd == "_play":
        player(sys.argv[2])
    elif cmd == "stop":
        kill_previous()
    elif cmd == "on":
        DISABLED.unlink(missing_ok=True)
        print("tts: on")
    elif cmd == "off":
        DISABLED.touch()
        kill_previous()
        print("tts: off")
    elif cmd == "toggle":
        sys.argv[1] = "on" if DISABLED.exists() else "off"
        main()
    elif cmd == "say":
        speak_detached(clean(" ".join(sys.argv[2:]) or sys.stdin.read(), cfg()))
    elif cmd == "status":
        print("tts:", "off" if DISABLED.exists() else "on")
        print("config:", json.dumps(cfg()))
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
