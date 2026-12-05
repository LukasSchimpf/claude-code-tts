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

## More settings from inside Claude Code

Extend `/tts` to the other config keys (`max_chars`, `code_placeholder`), e.g.
a general `/tts set <key> <value>`.

## Spoken rewrite layer (interpretation before speaking)

**Problem:** the reply is read exactly as written, minus markdown. Details that
matter visually get lost or garbled:
- **Exact spelling of code:** `/tts replay` vs `/tts-replay` sound identical;
  the hyphen, slash, dot or underscore is the important part.
- **Visual formatting:** tables, lists, diagrams and paths read badly or are
  hard to follow by ear.
- **Things that aren't numbers:** commit hashes (`207073b`), versions, IDs and
  ports read as numbers or noise.
- **Jargon:** project names and uncommon terms are mispronounced.

**First approach (in progress):** the Hands-free output style
(`mod/output-styles/hands-free.md`) has Claude write replies for listening in
the first place: no extra latency, model or hardware, and Claude knows best
which details matter. Refine it from real use. Variant to consider: keep the
normal visual reply and append a hidden spoken version (a fenced `spoken`
block the mod hides with a `CodeBlock` render hook and the engine prefers).

**Fallback idea:** a step between the reply and the TTS engine produces a
"spoken version" that is then read verbatim. In rising order of effort:
1. **Rules (no model):** speak punctuation inside code spans (`tts-replay` →
   "tts dash replay"), describe hashes ("commit 2 0 7 0") or skip them,
   read tables row by row, shorten long paths to the file name.
2. **Pronunciation dictionary:** user-editable regex → spoken-form pairs
   (e.g. `JSON` → "jay-son", `kubectl` → "cube control"). Prior art:
   VoiceMode's `VOICEMODE_PRONOUNCE`.
3. **Model rewrite:** a small model (e.g. Haiku, or a local model: a 3 to 4B
   model at Q4 fits next to Kokoro on a 6 GB GPU and, streamed paragraph by
   paragraph, should start speaking in about 1 to 1.5 s) rewrites the
   reply for listening: reads code precisely, describes visual structure,
   summarizes long output, sounds conversational. Must stay off the main
   session's tokens and keep latency low (start speaking the first rewritten
   chunk while the rest is processed).

**Notes:** the rewrite could also produce SSML-like hints (pauses, emphasis)
if the engine supports them. Keep the raw text for replay and for comparison.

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
