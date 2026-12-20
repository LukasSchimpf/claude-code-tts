# claude-code-tts

A lightweight read-aloud plugin for Claude Code. When Claude finishes a reply,
the reply is spoken by a local TTS engine. Playback stops when you send your
next message, press a hotkey, or start dictating.

- **No tokens used.** The model never calls anything. The plugin hooks Claude
  Code's events directly, after the reply is done.
- **The text is unchanged.** It reads the same text shown in the terminal, minus
  markdown symbols, code blocks and URLs.
- **Doesn't block Claude Code.** The engine starts a detached player and returns
  at once.
- **Local.** Audio is synthesized on your machine; nothing goes to a cloud service.

## Install

1. Run a [Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI) server on
   `127.0.0.1:8880` (Docker, the [VoiceMode](https://github.com/mbailey/voicemode)
   installer, or any other way).
2. At the Claude Code prompt:

   ```
   /plugin install tts --marketplace LukasSchimpf/claude-code-tts
   ```

That's it: the next reply is read aloud.

**Optional extras:**

- A hotkey that stops reading, or reads the last reply again when it's quiet,
  in `~/.claude/keybindings.json` (a plugin can't set keys for you):

  ```json
  {
    "$schema": "https://www.schemastore.org/claude-code-keybindings.json",
    "bindings": [
      { "context": "Chat", "bindings": { "ctrl+q": "command:tts-stop-or-replay" } }
    ]
  }
  ```

- The `tts` command in a normal terminal: link the bundled engine onto your
  `PATH`. `claude plugin list` shows where the plugin lives (`Read from:` or its
  install folder):

  ```sh
  ln -sf <plugin folder>/engine/speak.py ~/.local/bin/tts
  ```

**Uninstall:** `/plugin uninstall tts`. Your settings stay in
`~/.config/claude-tts/` until you delete them.

## Hands-free mode

Hands-free mode means working by voice alone: you dictate your messages
(Claude Code's built-in `/voice`, or any speech-to-text tool) and listen to
the replies, without needing to look at the screen.

The plugin ships an output style for this, **Hands-free** (`tts:Hands-free`).
It asks Claude to write replies to be heard rather than read:

- the answer first, short (about 30 to 60 seconds of speech), offering detail
  instead of dumping it
- no tables, headings, code blocks or symbol-heavy text
- names and commands spoken precisely ("slash tts dash replay"), long IDs like
  commit hashes summarized instead of read out
- options numbered in words, so you can answer "the second one"
- dictated messages read charitably, with a short confirming question when a
  misheard word would matter

Only the presentation changes: Claude's reasoning, tool use and code are the
same, and Claude Code's coding instructions stay active. The style is
installed with the plugin but not switched on. To use it, pick it in
`/config` → Output style, and switch back to `default` when you're at the
screen again.

## Dependencies

| What | Used for | Notes |
|---|---|---|
| Linux | platform | any distro with PulseAudio or PipeWire (`pipewire-pulse`) |
| Python 3.8+ | the engine | standard library only, no pip installs |
| [Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI) | speech synthesis | a **local** server at `127.0.0.1:8880` (OpenAI-compatible `/v1/audio/speech`). Offline once the model is downloaded. |
| `paplay` (`pulseaudio-utils`) | audio output | plays a raw 24 kHz PCM stream |

If the TTS server is unreachable, nothing is spoken and the error goes to the log.

## Usage

These commands run locally, with no model turn, and work while Claude is replying:

| Command | Effect |
|---|---|
| `/tts` | show status (`/tts help` for all commands) |
| `/tts on` / `off` / `toggle` | enable / disable speaking |
| `/tts stop`, `/tts-stop` | stop current playback |
| `/tts replay`, `/tts-replay` | read this session's last reply again (works while off too) |
| `/tts-stop-or-replay`, your hotkey | stop if speaking, else replay |
| `/tts speed 1.5` | speaking rate, 0.25 to 4 |
| `/tts voice af_bella` | voice; blends like `af_sky+af_bella` work |
| `/tts voices` | list the server's voices |
| `/tts say text` | speak some text |

The status line shows a `tts:` segment at its end: the voice, and the speed
when it isn't 1 (`tts: Sky`, `tts: Sky · 1.5×`), or `tts: off`. It is added
after your own status line command's output, if you have one (terminal only).

Playback stops when you send a message, press your hotkey, or press the
key bound to dictation (`voice:pushToTalk`, space by default).

The same commands work in a terminal as `tts <command>` (see Optional extras).
There, `tts replay` reads the latest reply of any session.

## How it works

```
mod/                      the Claude Code plugin
  hooks/register.ts       wires the engine into Claude Code
  engine/speak.py         the engine: text cleanup, synthesis, playback
  output-styles/          the Hands-free output style

Claude finishes a reply
  └─ turn.complete ─► speak.py hook
                    ├─ strips markdown / code blocks / URLs
                    └─ spawns a detached player (own process group)
                         ├─ splits text into chunks, synthesizes the next while the current plays
                         └─ Kokoro (HTTP, raw PCM) ─► one paplay stream

You send a message / press the dictation key
  └─ speak.py stop   (kills the player)

The hotkey ─► speak.py stop-or-replay   (stop if playing, else speak this
                                         session's last reply)

/tts … ─► speak.py <command>;  status line ◄─ speak.py status --json
```

The repository root is a plugin marketplace (`.claude-plugin/marketplace.json`)
listing the plugin in `mod/`.

## Configuration

`~/.config/claude-tts/config.json` (or `$CLAUDE_TTS_HOME/config.json`). Every key
is optional, and `/tts speed` and `/tts voice` write it for you. Defaults are in
`speak.py`; `mod/engine/config.example.json` lists them.

| Key | Default | Meaning |
|---|---|---|
| `kokoro_url` | `http://127.0.0.1:8880/v1/audio/speech` | TTS endpoint (any OpenAI-compatible server that returns `pcm` at 24 kHz) |
| `model` | `kokoro` | model name sent with each request; a proxy such as LiteLLM may name Kokoro differently |
| `api_key_file` | `""` | a file holding the server's key, sent as `Authorization: Bearer`; empty for a server without a key. A path, so the key never sits in the config |
| `voice` | `af_sky` | Kokoro voice (`/tts voices` to list) |
| `speed` | `1.0` | speaking rate |
| `max_chars` | `0` | truncate long replies (0 = no limit) |
| `code_placeholder` | `""` | text spoken in place of a code block (empty = skip silently) |

A plain Kokoro-FastAPI on `127.0.0.1:8880` needs none of these keys. For Kokoro
behind a server that wants a key and its own model name (a LiteLLM proxy, for
example), the config could look like this; the key itself stays in its own file:

```json
{
  "kokoro_url": "https://tts.example.lan/v1/audio/speech",
  "model": "tts-kokoro",
  "api_key_file": "~/.config/claude-tts/key"
}
```

Such servers often don't offer `/v1/audio/voices`, so `/tts voices` can't list
the voices there: set one directly with `/tts voice af_heart`.

Runtime files (player PID, `tts.log`, `last.txt` for `tts replay`) are in
`~/.local/state/claude-tts/`.
`CLAUDE_TTS_ENGINE` points the plugin at another copy of `speak.py`.

## Development

Clone the repo and install from the clone, so the plugin runs straight from
your working copy:

```sh
git clone https://github.com/LukasSchimpf/claude-code-tts.git
claude plugin marketplace add ./claude-code-tts
claude plugin install tts@claude-tts
```

After editing `mod/`, run `/reload-plugins`. `claude plugin validate mod` checks
the plugin. Tests: `claude plugin test mod` for the plugin,
`python3 -m unittest discover -s tests` for the engine.

## Troubleshooting

- **No sound:** check Kokoro (`curl -s localhost:8880/v1/models`) and audio
  (`paplay -v some.wav`). Errors go to `~/.local/state/claude-tts/tts.log`.
- **Plugin not active:** `claude plugin list` should show `tts@claude-tts`
  enabled; run `/reload-plugins` or restart Claude Code.
- **Spoken twice:** the VoiceMode plugin's `converse` tool, or an old
  `Stop` hook in `settings.json` calling `speak.py`, also speaks. Remove one.
- **Chunks overlap or `stop` doesn't stop:** some sinks (e.g. WSLg's RDP sink)
  buffer whole clips by default. That's why the player uses one raw stream with
  `--latency-msec=150`. Keep that flag if you change the player.
- It speaks in **every** Claude Code session on the machine. Use `/tts off`
  when you don't want it.

## Backlog

See [BACKLOG.md](BACKLOG.md).
