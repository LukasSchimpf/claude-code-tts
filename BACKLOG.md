# Backlog

Not in priority order.

## Interrupt a long reply

**Problem:** You can't easily stop a long reply while it's being read. `! tts stop`
works, but Claude then replies to the `!` command ("you ran tts stop…"), and
that reply gets read aloud too.

**Options:**
- Set `"respondToBashCommands": false` in `~/.claude/settings.json`. Claude
  then adds `!` command output to context without replying, so `! tts stop`
  stays silent. This is the quick fix, but it applies to every `!` command.
- **Stop when you start talking:** stop playback when dictation starts. This needs
  a signal: a Claude Code hook for voice-input start (check whether one exists),
  or a mic voice-activity detector (watch out for the speaker feeding back into the mic).
- **A key:** a desktop-wide hotkey (e.g. `sxhkd`, GNOME/KDE custom shortcut)
  bound to `tts stop`. Simple and dependable, but configured outside Claude Code.
- **A Claude Code mod or local slash command** that runs `tts stop` without a model
  turn. Check what the plugin system allows.

## Voice speed from inside Claude Code

**Goal:** something like `/tts speed 1.5` sets the playback rate for all future readouts.

**Notes:**
- The `speed` config key already exists (`config.json`). This needs a way to
  set it plus a CLI subcommand: `tts speed 1.5` → writes `config.json`.
- The Claude Code entry point has the same problem as interrupting: a normal
  slash command starts a model turn (uses tokens, and the reply gets spoken).
  Prefer an approach without a model turn: `!` with `respondToBashCommands: false`,
  or a local command/mod.
- Later, extend it into a general `tts set <key> <value>` for other voice settings.

## Voice selection / more voices

**Goal:** choose and customize voices.

**Notes:**
- Kokoro already ships ~68 voices across ~9 languages (prefix = language +
  gender, e.g. `af_` American female, `bm_` British male) and supports
  blending (`"af_sky+af_bella"`). Possibly enough for a first version: `tts voice <id>`,
  `tts voices` to list.
- If that's not enough: alternative local engines (e.g. Piper for many
  lightweight voices, or a voice-cloning model). Keep the engine behind the
  OpenAI-compatible `/v1/audio/speech` interface so it stays swappable.

## Conversational summaries

Optionally rewrite the reply into something more conversational before speaking
(e.g. a small model call in the player). Must stay off the main session's tokens.
