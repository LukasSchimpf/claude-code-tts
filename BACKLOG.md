# Backlog

Not in priority order.

## Voice selection / more voices

**Goal:** choose and customize voices.

**Status:** basic version done: `/tts voice <id>`, `/tts voices`.

**Next:**
- Kokoro ships ~68 voices across ~9 languages (prefix = language + gender,
  e.g. `af_` American female, `bm_` British male) and supports blending
  (`af_sky+af_bella`, also weighted). A friendlier picker (pane or menu) could help.
- If that's not enough: alternative local engines (e.g. Piper for many
  lightweight voices, or a voice-cloning model). Keep the engine behind the
  OpenAI-compatible `/v1/audio/speech` interface so it stays swappable.

## Start dictation after the reply is read

**Goal:** once the reply has been read out, wait a moment (e.g. 2 s), then turn
Claude Code's voice input on, so you can answer hands-free.

**Status:** deferred. The plugin API has no way to start Claude Code's voice
recording: no `$.voice` noun, and `voice:pushToTalk` can only be pressed by
the person. Needs:
- a signal when playback ends (the engine's player knows; it could notify the
  mod, e.g. through a file the mod polls or a `$.process.spawn` stream), and
- a way to start recording: a future API, or our own recording (e.g. via
  VoiceMode's whisper server) that types the transcript into the prompt
  (`prompt.fill`/`prompt.edit` events may allow that).

## Replay per session

**Problem:** with several Claude Code sessions open, the replay hotkey reads
the last reply of whichever session spoke most recently, not of the session
you're in. In session A, `ctrl+q` may replay session B's reply.

**Idea:** keep the last reply per session.
- The engine stores it as `last-<session_id>.txt` (and still `last.txt`, the
  latest of any session, for `tts replay` in a terminal).
- The mod passes the session ID along: the Stop event carries `session_id`,
  and the mod remembers its own session's ID for `/tts replay` and the hotkey.
- Clean up files of old sessions (e.g. older than a week).

**Related, to decide:** stop and new replies are global today (one audio
output: a new reply from any session cuts off the current one, and stop in
any session stops it). That's probably right, but worth confirming.

## Turning TTS on switches to the Hands-free style

**Goal:** `/tts on` (and `/tts toggle` to on) also selects the Hands-free
output style, so replies are written to be heard. It only sets the style at
that moment: the user can still pick another style afterwards, and TTS stays
on. `/tts off` switches the style back to what it was before `/tts on`
(the style is only useful with TTS), unless the user picked another style in
the meantime.

**How, to check:** the plugin API has no call that sets the output style (the
`prompt.compose` input only reports it). Candidates:
- write `outputStyle: "tts:Hands-free"` to the user's settings (as
  `/output-style` does) and check whether the running session picks it up;
- or, while TTS is on, add the style's text to the system prompt through a
  `prompt.compose` hook, unless another style is selected. Only if the first
  doesn't take effect, since it bypasses the style picker.

## Optional voice input that tidies up dictation (experimental, speculative)

**Problem:** spoken thoughts often come out unclear: repeated phrases,
false starts, ideas in a rambling order. Claude Code's built-in dictation sends
the transcript as it is.

**Idea:** widen the project's scope with an alternative voice input that
interprets the transcript before it's sent as the prompt: removes repetition
and filler, fixes misheard technical words, puts the request in a clear form,
without changing what is asked.

**Must:** strictly opt-in. By default everything works on the raw voice input
(Claude Code's own dictation, unchanged). The tidy-up is an experimental
setting the user turns on.

**Open questions:**
- Recording and transcription: own recording plus a local speech-to-text
  server (e.g. whisper, as VoiceMode uses), or hook into Claude Code's
  dictation if the API ever exposes its transcript before submit
  (`prompt.submit` could rewrite the text; it would apply to typed prompts too
  unless it can tell dictation apart).
- Who rewrites: a small local model (fast, free) or a Claude model call
  (`$.model`; costs tokens, which the project avoids by default).
- Showing the result: let the user see, edit or reject the tidied prompt
  before it's sent, and keep the raw transcript available.
- Shares groundwork with "Start dictation after the reply is read".

## Hotkey without editing keybindings.json

**Problem:** the stop-or-replay hotkey needs a manual entry in
`~/.claude/keybindings.json` (`"ctrl+q": "command:tts-stop-or-replay"`). On a
new machine it silently does nothing until the user adds it.

**Goal:** the hotkey works as soon as the plugin is installed or first used,
and the user can change it from inside the session, e.g. `/tts key ctrl+e`
(and `/tts key off`), shown in `/tts` status.

**How, to check:** the plugin API has no call to register a keybinding.
Candidates:
- handle the key in the mod's own `ui.key` hook at the prompt: match the
  configured chord, run stop-or-replay, don't pass the key on. The chord lives
  in the engine's `config.json`, so `/tts key` changes it with no file edits
  and no restart. Check that the hook sees the key while Claude is responding,
  and that it can't shadow a key Claude Code itself needs.
- or, on first use, offer to add the entry to `~/.claude/keybindings.json`
  (merging, never overwriting), and have `/tts key` rewrite it. Touches the
  user's own config file, so ask first.

Either way: default `ctrl+q`, skip it if the user already bound that key to
something else, and keep `/tts-stop-or-replay` working for people who bind it
themselves.

## Plug and play: set up everything the plugin needs

**Problem:** the plugin assumes a voice server (Kokoro) is already running and
that its other dependencies are installed. On a fresh machine nothing is read
aloud and nothing says why: the player fails silently and the hotkey just
keeps "replaying".

**Requirements:**
- The plugin assumes nothing else is set up or running.
- It notices what's missing and tells the user, in the session.
- Setup either installs what's missing for the user, only with their consent
  (saying what will be downloaded or changed first), or gives them clear
  instructions to do it themselves.

**Status:** requirements only; how to do it is not decided yet.

## More settings from inside Claude Code

Extend `/tts` to the other config keys (`max_chars`, `code_placeholder`), e.g.
a general `/tts set <key> <value>`.

## Done

- **Interrupt a long reply:** stop when the dictation key (`voice:pushToTalk`)
  is pressed, via the mod's `ui.key` hook; a stop hotkey (`ctrl+q` →
  `command:tts-stop`); `/tts stop`. (Watching the hint line for "listening…"
  did not work: dictation state never shows there.)
- **Voice speed from inside Claude Code:** `/tts speed 1.5`, shown in the
  status line when it isn't 1.
- **One-step install:** the engine ships inside the plugin (`mod/engine/`), and
  the plugin hooks Claude Code's Stop and prompt-submit events itself, so
  `/plugin install` replaces cloning the repo and editing `settings.json`.
  Settings moved to `~/.config/claude-tts/`.
- **Replay the last reply:** the engine keeps the last reply (`last.txt`);
  `/tts replay`, `/tts-replay`, and the hotkey's `/tts-stop-or-replay` (stop if
  speaking, else replay), bound to `ctrl+q`.
- **Replies written for listening:** the Hands-free output style
  (`mod/output-styles/hands-free.md`) has Claude write replies to be heard,
  which covered the planned rewrite layer (rules, pronunciation, model rewrite).
