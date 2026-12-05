# claude-tts

A minimal read-aloud tool for Claude Code. When Claude finishes a reply,
the final message is spoken through a local TTS engine. When you submit your
next prompt, playback stops.

It runs as a Claude Code **hook**, not as an MCP tool or a skill, so:

- **No tokens used.** The model never calls anything; the hook runs after the reply is done.
- **The text is unchanged.** It reads the same text shown in the terminal, minus
  markdown symbols, code blocks and URLs.
- **Doesn't block Claude Code.** The hook starts a detached player and returns right away.

## How it works

```
Claude finishes a reply
  └─ Stop hook ─► speak.py hook
                    ├─ reads `last_assistant_message` from the hook JSON (stdin)
                    ├─ strips markdown / code blocks / URLs
                    └─ spawns a detached player (own process group)
                         ├─ splits text into chunks, synthesizes the next while the current plays
                         ├─ Kokoro (HTTP, raw PCM) ─► one paplay stream
                         └─ fallback: Windows SAPI via powershell.exe

You submit a prompt
  └─ UserPromptSubmit hook ─► speak.py stop   (kills the player)
```

## Dependencies

| What | Used for | Notes |
|---|---|---|
| Python 3.8+ | the script | standard library only, no pip installs |
| [Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI) | primary TTS engine | runs **locally** at `127.0.0.1:8880` (OpenAI-compatible `/v1/audio/speech`). Installed and started here by the [VoiceMode](https://github.com/mbailey/voicemode) plugin, but any instance works. Offline once installed. |
| `paplay` (pulseaudio-utils) | audio output | on WSL2 it talks to WSLg's PulseAudio server (`/mnt/wslg/PulseServer`) |
| `powershell.exe` | fallback engine | WSL only; uses Windows' built-in `System.Speech` voice when Kokoro is unreachable |

No audio leaves your machine and no cloud service is used.

## Install

```sh
git clone <this repo> ~/.claude/tts
cp ~/.claude/tts/config.example.json ~/.claude/tts/config.json   # optional
ln -sf ~/.claude/tts/speak.py ~/.local/bin/tts                    # optional CLI
```

Add the hooks to `~/.claude/settings.json` (merge with any existing `hooks`):

```json
{
  "hooks": {
    "Stop": [
      { "hooks": [{ "type": "command", "timeout": 10,
        "command": "python3 \"$HOME/.claude/tts/speak.py\" hook 2>/dev/null || true" }] }
    ],
    "UserPromptSubmit": [
      { "hooks": [{ "type": "command", "timeout": 5,
        "command": "python3 \"$HOME/.claude/tts/speak.py\" stop 2>/dev/null || true" }] }
    ]
  }
}
```

Run `/hooks` once, or restart Claude Code, to load them.

## Usage

Run these from Claude Code's prompt with a `!` prefix (e.g. `! tts off`) so the
model isn't involved:

| Command | Effect |
|---|---|
| `tts on` / `tts off` / `tts toggle` | enable / disable speaking (state is the `disabled` flag file) |
| `tts stop` | stop current playback |
| `tts say "text"` | speak arbitrary text (also reads stdin) |
| `tts status` | show on/off and effective config |

## Configuration

`config.json` (all keys optional; defaults in `speak.py`):

| Key | Default | Meaning |
|---|---|---|
| `kokoro_url` | `http://127.0.0.1:8880/v1/audio/speech` | TTS endpoint (any OpenAI-compatible server that returns `pcm` at 24 kHz) |
| `voice` | `af_sky` | Kokoro voice (`curl localhost:8880/v1/audio/voices` to list) |
| `speed` | `1.0` | speaking rate |
| `max_chars` | `0` | truncate long replies (0 = no limit) |
| `code_placeholder` | `""` | text spoken in place of a code block (empty = skip silently) |

## Troubleshooting

- **No sound:** check Kokoro (`curl -s localhost:8880/v1/models`) and audio
  (`paplay -v some.wav`). Errors are logged to `tts.log`.
- **Hooks not firing:** run `/hooks` or restart Claude Code; check `jq .hooks ~/.claude/settings.json`.
- **Chunks overlap or `stop` doesn't stop:** WSLg's RDP audio sink buffers whole
  clips by default. That's why the player uses one raw stream with
  `--latency-msec=150`. Keep that flag if you change the player.
- **Spoken twice:** the VoiceMode plugin's `converse` tool also speaks. Use one or the other.
- It's a user-level hook, so it speaks in **every** Claude Code session on the
  machine. Use `tts off` when you don't want it.

## Ideas / next steps

- Conversational summaries: send the reply to a small model to rewrite before speaking.
- Per-project or per-session toggle.
