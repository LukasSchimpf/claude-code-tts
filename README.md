# claude-tts

A minimal read-aloud tool for Claude Code. When Claude finishes a reply,
the final message is spoken through a local TTS engine. When you submit your
next prompt, playback stops.

Two parts:

- **The engine** (`speak.py`): runs as a Claude Code **hook**, not as an MCP tool or a skill.
- **The mod** (`mod/`, optional): a Claude Code plugin that adds `/tts` commands, a
  status indicator, and stops playback when you start dictating.

Neither involves the model, so:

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
                         └─ Kokoro (HTTP, raw PCM) ─► one paplay stream

You submit a prompt
  └─ UserPromptSubmit hook ─► speak.py stop   (kills the player)

With the mod installed:
  /tts …, /tts-stop, a hotkey ─► speak.py <command>   (runs locally, no model turn)
  your dictation key (voice:pushToTalk) ─► speak.py stop
  status line under the prompt ◄─ speak.py status --json
```

## Dependencies

| What | Used for | Notes |
|---|---|---|
| Linux | platform | any distro with PulseAudio or PipeWire (`pipewire-pulse`) |
| Python 3.8+ | the script | standard library only, no pip installs |
| [Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI) | TTS engine | runs **locally** as a separate server at `127.0.0.1:8880` (OpenAI-compatible `/v1/audio/speech`). Install it any way you like (Docker, the [VoiceMode](https://github.com/mbailey/voicemode) installer, …). Offline once the model is downloaded. |
| `paplay` (`pulseaudio-utils`) | audio output | plays a raw 24 kHz PCM stream |

No audio leaves your machine and no cloud service is used. If the TTS server is
unreachable, nothing is spoken and the error goes to `tts.log`.

## Install

```sh
git clone https://github.com/LukasSchimpf/claude-code-tts.git ~/.claude/tts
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

### The mod (optional)

The repo is also a plugin marketplace. Install the mod from your clone:

```sh
claude plugin marketplace add ~/.claude/tts
claude plugin install tts@claude-tts
```

or from GitHub, at the Claude Code prompt:

```
/plugin install tts --marketplace LukasSchimpf/claude-code-tts
```

The mod expects the engine at `~/.claude/tts/speak.py`; set `CLAUDE_TTS_ENGINE`
to use another path. A hotkey for stopping goes in `~/.claude/keybindings.json`:

```json
{
  "$schema": "https://www.schemastore.org/claude-code-keybindings.json",
  "bindings": [
    { "context": "Chat", "bindings": { "ctrl+q": "command:tts-stop" } }
  ]
}
```

## Usage

### With the mod

These run locally, without a model turn, and work while Claude is replying:

| Command | Effect |
|---|---|
| `/tts` | show status (`/tts help` for all commands) |
| `/tts on` / `off` / `toggle` | enable / disable speaking |
| `/tts stop`, `/tts-stop`, your hotkey | stop current playback |
| `/tts speed 1.5` | speaking rate, 0.25 to 4 |
| `/tts voice af_bella` | voice; blends like `af_sky+af_bella` work |
| `/tts voices` | list the server's voices |
| `/tts say text` | speak some text |

The status line under the prompt shows `🔊 TTS on · af_sky` (the speed is
shown only when it isn't 1), or `🔇 TTS off`. Pressing the dictation key
stops playback.

### Without the mod

Run the CLI from Claude Code's prompt with a `!` prefix (e.g. `! tts off`), or
from any terminal. Claude replies to `!` commands unless `respondToBashCommands`
is `false`, and that reply is then read aloud.

| Command | Effect |
|---|---|
| `tts on` / `tts off` / `tts toggle` | enable / disable speaking (state is the `disabled` flag file) |
| `tts stop` | stop current playback |
| `tts speed [N]` / `tts voice [ID]` | show or set speed / voice |
| `tts voices` | list available voices |
| `tts say "text"` | speak arbitrary text (also reads stdin) |
| `tts status [--json]` | show on/off and effective config |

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
- **Chunks overlap or `stop` doesn't stop:** some sinks (e.g. WSLg's RDP sink)
  buffer whole clips by default. That's why the player uses one raw stream with
  `--latency-msec=150`. Keep that flag if you change the player.
- **Spoken twice:** the VoiceMode plugin's `converse` tool also speaks. Use one or the other.
- **Mod commands missing:** `claude plugin list` should show `tts@claude-tts`
  enabled; after editing `mod/`, run `/reload-plugins`.
- It's a user-level hook, so it speaks in **every** Claude Code session on the
  machine. Use `tts off` when you don't want it.

## Backlog

See [BACKLOG.md](BACKLOG.md).
