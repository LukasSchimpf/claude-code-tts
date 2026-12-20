#!/usr/bin/env python3
"""Lightweight read-aloud for Claude Code replies.

Called by the Claude Code mod in this plugin (or by a Stop settings hook); no model
involvement, no tokens. Speaks the final assistant message via a local Kokoro server (OpenAI-compatible speech API),
played through paplay (PulseAudio / PipeWire). Failures go to tts.log.

Usage:
  speak.py hook          # Stop hook: reads hook JSON on stdin
  speak.py on|off|toggle # enable / disable speaking
  speak.py stop          # stop current playback
  speak.py replay [--stdin]  # read the last reply again (even while off)
  speak.py stop-or-replay [--stdin]  # stop if speaking, else replay (hotkey)
                         # --stdin: replay that text instead (the mod passes
                         # its own session's reply; empty = nothing to replay)
  speak.py speed [N] | voice [ID] | voices
  speak.py status [--json]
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

# Settings live outside the plugin folder, which plugin updates replace.
_home = Path.home()
CONF_DIR = Path(os.environ.get("CLAUDE_TTS_HOME") or
                Path(os.environ.get("XDG_CONFIG_HOME") or _home / ".config") / "claude-tts")
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME") or _home / ".local/state") / "claude-tts"
CONFIG = CONF_DIR / "config.json"      # user settings (speed, voice, ...)
DISABLED = CONF_DIR / "disabled"       # flag file: present = off
PIDFILE = STATE_DIR / "player.pid"
LOG = STATE_DIR / "tts.log"
LAST = STATE_DIR / "last.txt"          # latest reply of any session

DEFAULTS = {
    "kokoro_url": "http://127.0.0.1:8880/v1/audio/speech",
    "model": "kokoro",       # the model name the server expects (a LiteLLM router: its name for Kokoro)
    "api_key_file": "",      # a file holding a key, sent as "Authorization: Bearer"; "" = no key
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
        STATE_DIR.mkdir(parents=True, exist_ok=True)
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

def is_playing() -> bool:
    try:
        os.kill(int(PIDFILE.read_text()), 0)
        return True
    except Exception:
        return False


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


def auth(c: dict) -> dict:
    """The Authorization header for servers that need a key (api_key_file), else nothing."""
    if not c.get("api_key_file"):
        return {}
    return {"Authorization": "Bearer " + Path(c["api_key_file"]).expanduser().read_text().strip()}


def kokoro(text: str, c: dict) -> bytes:
    body = json.dumps({
        "model": c["model"], "input": text, "voice": c["voice"],
        "speed": c["speed"], "response_format": "pcm",
    }).encode()
    req = urllib.request.Request(c["kokoro_url"], data=body,
                                 headers={"Content-Type": "application/json", **auth(c)})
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
    # Small latency keeps sinks that buffer aggressively (e.g. WSLg's RDP
    # sink) from swallowing the whole clip, so killing paplay stops the sound.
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


def player(text_file: str):
    """Detached worker: owns its own process group so `stop` can kill it."""
    kill_previous()
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    PIDFILE.write_text(str(os.getpid()))
    c = cfg()
    try:
        text = Path(text_file).read_text()
        os.unlink(text_file)
        try:
            play_kokoro(text, c)
        except Exception as e:
            log(f"TTS failed: {e!r} (is the server at {c['kokoro_url']} up?)")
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
    msg = data.get("last_assistant_message") or ""
    if not msg:
        return
    text = clean(msg, cfg())
    try:  # kept even while off, so `replay` can read it on request
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        LAST.write_text(text)
    except Exception:
        pass
    if DISABLED.exists():
        return
    speak_detached(text)


def set_config(key, value):
    try:
        c = json.loads(CONFIG.read_text())
    except Exception:
        c = {}
    c[key] = value
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(c, indent=2) + "\n")


def voices(c):
    url = c["kokoro_url"].rsplit("/audio/speech", 1)[0] + "/audio/voices"
    with urllib.request.urlopen(urllib.request.Request(url, headers=auth(c)), timeout=5) as r:
        return [v["id"] if isinstance(v, dict) else v
                for v in json.load(r)["voices"]]


def fail(msg):
    print(msg, file=sys.stderr)
    sys.exit(2)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    arg = sys.argv[2] if len(sys.argv) > 2 else None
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
        CONF_DIR.mkdir(parents=True, exist_ok=True)
        DISABLED.touch()
        kill_previous()
        print("tts: off")
    elif cmd == "toggle":
        sys.argv[1] = "on" if DISABLED.exists() else "off"
        main()
    elif cmd == "stop-or-replay":     # one hotkey: stop if speaking, else replay
        if is_playing():
            kill_previous()
            print("stopped")
        else:
            sys.argv[1] = "replay"
            main()
            print("replaying")
    elif cmd == "replay":
        if arg == "--stdin":
            text = clean(sys.stdin.read(), cfg())
        else:
            try:
                text = LAST.read_text()
            except FileNotFoundError:
                text = ""
        if not text.strip():
            fail("nothing to replay yet")
        speak_detached(text)
    elif cmd == "say":
        speak_detached(clean(" ".join(sys.argv[2:]) or sys.stdin.read(), cfg()))
    elif cmd == "speed":
        if arg is None:
            print(cfg()["speed"])
            return
        try:
            v = float(arg.rstrip("xX×"))
        except ValueError:
            fail(f"not a number: {arg}")
        if not 0.25 <= v <= 4:
            fail("speed must be between 0.25 and 4")
        set_config("speed", v)
        print(f"speed: {v:g}x")
    elif cmd == "voice":
        if arg is None:
            print(cfg()["voice"])
            return
        try:
            known = voices(cfg())
        except Exception:
            known = None          # server down: accept as-is
        parts = arg.split("+")    # Kokoro blends: af_sky+af_bella
        if known is not None and any(p not in known for p in parts):
            fail(f"unknown voice: {arg} (try: tts voices)")
        set_config("voice", arg)
        print(f"voice: {arg}")
    elif cmd == "voices":
        try:
            print(" ".join(voices(cfg())))
        except Exception as e:
            fail(f"could not list voices: {e} (Kokoro-FastAPI lists them; other servers, such as a "
                 "LiteLLM router, may not: set one with tts voice ID)")
    elif cmd == "status":
        c = cfg()
        on = not DISABLED.exists()
        if arg == "--json":
            print(json.dumps({"enabled": on, "speed": c["speed"],
                              "voice": c["voice"]}))
        else:
            print("tts:", "on" if on else "off")
            print("config:", json.dumps(c))
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
