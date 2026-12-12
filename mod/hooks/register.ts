import type { EngineInterface, Register } from 'claude-code'

// The mod wires the engine (engine/speak.py, shipped in this plugin) into
// Claude Code. Every action shells out to it, so the engine stays usable on
// its own (`tts ...` in a terminal). CLAUDE_TTS_ENGINE overrides its path.
// $0 is the bundled engine's path, passed as sh's first argument.
const ENGINE_SH = 'exec python3 "${CLAUDE_TTS_ENGINE:-$0}" "$@"'

type Status = { enabled: boolean; speed: number; voice: string }

// This session's last reply, for replay. The engine's own last.txt holds the
// latest reply of any session. Kept with the conversation, so it survives a
// plugin reload and `claude --resume`.
const REPLY = { plugin: 'tts', key: 'reply' } as const
// A kept value holds 100,000 serialized characters; escapes can double a
// character. A longer reply replays its beginning.
const REPLY_MAX = 49_000

const USAGE = [
  '/tts                 show status',
  '/tts on | off | toggle',
  '/tts stop            stop reading (also: /tts-stop)',
  '/tts replay          read the last reply again (also: /tts-replay)',
  'hotkey               /tts-stop-or-replay: stop if speaking, else replay',
  '/tts speed 1.5       set speed (0.25 to 4)',
  '/tts voice af_bella  set voice (blends: af_sky+af_bella)',
  '/tts voices          list voices',
  '/tts say <text>      speak some text',
].join('\n')

async function engine($: EngineInterface, args: string[], stdin?: string) {
  const bundled = `${$.plugin.root}/engine/speak.py`
  const r = await $.process.run(['sh', '-c', ENGINE_SH, bundled, ...args], {
    timeoutMs: 10_000,
    ...(stdin === undefined ? {} : { stdin }),
  })
  return { ok: r.exitCode === 0, out: (r.stdout + r.stderr).trim() }
}

// `replay` or `stop-or-replay`, of this session's reply ('' = none yet)
async function replay($: EngineInterface, sub: string) {
  const { value = '' } = await $.state.get(REPLY)
  return engine($, [sub, '--stdin'], value)
}

// "af_sky" -> "Sky"; blends "af_sky+af_bella(2)" -> "Sky + Bella"
function voiceName(id: string): string {
  return id
    .split('+')
    .map(part => part.replace(/\(.*\)$/, '').replace(/^[a-z]{2}_/, ''))
    .map(name => name.charAt(0).toUpperCase() + name.slice(1))
    .join(' + ')
}

// Latest engine status, or 'missing' when the engine can't be run. A module
// variable is enough: refresh() fills it again after a reload.
let current: Status | 'missing' | null = null

// Plain text, for command output: "TTS on · Sky · 1.5×" / "TTS off"
function describe(s: Status | 'missing'): string {
  if (s === 'missing') return 'TTS engine not found (set CLAUDE_TTS_ENGINE)'
  if (!s.enabled) return 'TTS off'
  const speed = s.speed === 1 ? '' : ` · ${s.speed}×`
  return `TTS on · ${voiceName(s.voice)}${speed}`
}

// The status line segment, styled like a dim label with a coloured value:
// "tts: Sky", "tts: Sky · 1.5×", "tts: off"
const DIM = '\x1b[38;5;60m'
const ON = '\x1b[38;5;158m'
const OFF = '\x1b[38;5;242m'
const WARN = '\x1b[38;5;217m'
const RESET = '\x1b[0m'

function segment(s: Status | 'missing'): string {
  if (s === 'missing') return `${DIM}tts: ${WARN}engine not found${RESET}`
  if (!s.enabled) return `${DIM}tts: ${OFF}off${RESET}`
  const speed = s.speed === 1 ? '' : ` ${DIM}·${ON} ${s.speed}×`
  return `${DIM}tts: ${ON}${voiceName(s.voice)}${speed}${RESET}`
}

async function refresh($: EngineInterface): Promise<string> {
  try {
    const r = await engine($, ['status', '--json'])
    current = JSON.parse(r.out) as Status
  } catch {
    current = 'missing'
  }
  $.ui.invalidate('ui.render')
  return describe(current)
}

export const register: Register = on => {
  // Module variable: throttles stops while the dictation key auto-repeats.
  let lastStop = 0

  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: 'tts',
      description: 'Read-aloud: status, on/off, stop, speed, voice',
      argumentHint: '[on|off|toggle|stop|replay|speed N|voice ID|voices|say TEXT]',
      immediate: true,
    })
    await $.command.register({
      name: 'tts-stop',
      description: 'Stop reading the reply aloud',
      immediate: true,
    })
    await $.command.register({
      name: 'tts-stop-or-replay',
      description: 'Stop reading if speaking, else read the last reply again (hotkey)',
      immediate: true,
    })
    await $.command.register({
      name: 'tts-replay',
      description: 'Read the last reply aloud again',
      immediate: true,
    })
    $.ui.status(undefined) // clear the row older versions pinned
    void refresh($)
    return next(e)
  })

  // Show the indicator at the end of the status line (after the user's own
  // status line command's output, if any).
  on('ui.render', { component: 'StatusLine' }, ($, e, next) => {
    if (current === null) return next(e)
    const own = e.props.text?.trimEnd()
    const text = own ? `${own}  ${segment(current)}` : segment(current)
    return next({ ...e, props: { ...e.props, text } })
  })

  on('command.run', { command: 'tts-stop-or-replay' }, async $ => {
    const r = await replay($, 'stop-or-replay')
    const icon = r.out.endsWith('stopped') ? '⏹' : '🔁'
    return { text: r.ok ? `${icon} ${r.out}` : r.out, isTextDisplayOnly: true }
  })

  on('command.run', { command: 'tts-replay' }, async $ => {
    const r = await replay($, 'replay')
    return { text: r.ok ? '🔁 replaying' : r.out, isTextDisplayOnly: true }
  })

  on('command.run', { command: 'tts-stop' }, async $ => {
    await engine($, ['stop'])
    return { text: '⏹ stopped', isTextDisplayOnly: true }
  })

  on('command.run', { command: 'tts' }, async ($, e) => {
    const [sub = 'status', ...rest] = e.args.trim().split(/\s+/).filter(Boolean)
    let text: string

    if (sub === 'status') {
      text = await refresh($)
    } else if (sub === 'help') {
      text = USAGE
    } else if (['on', 'off', 'toggle', 'stop', 'replay', 'speed', 'voice', 'voices', 'say'].includes(sub)) {
      const args = sub === 'say' ? [sub, rest.join(' ')] : [sub, ...rest]
      const r = sub === 'replay' ? await replay($, sub) : await engine($, args)
      const line = await refresh($)
      text = !r.ok ? `tts ${sub}: ${r.out}` : sub === 'voices' ? r.out : line
    } else {
      text = `Unknown: ${sub}\n${USAGE}`
    }
    return { text, isTextDisplayOnly: true }
  })

  // Read the finished reply aloud. The engine detaches its player and
  // returns at once, so this never holds Claude Code up.
  // The main loop's answer, at the end of each turn. (Not the classic Stop
  // settings hook: organizations' managed settings can keep plugins installed
  // by the user out of those.) Subagent turns and interrupted turns are skipped.
  on('turn.complete', async ($, e, next) => {
    const text = e.answer
    if (text && e.agentId === undefined && e.reason === 'answer') {
      void engine($, ['hook'], JSON.stringify({ last_assistant_message: text }))
        .catch(() => undefined)
      await $.state.set(REPLY, text.slice(0, REPLY_MAX), { lasts: 'transcript' })
    }
    return next(e)
  })

  // Sending a message stops playback. Also re-reads the status, so the
  // indicator catches changes made outside the mod (`tts speed 1.2`).
  on('prompt.submit', async ($, e, next) => {
    void engine($, ['stop']).catch(() => undefined)
    void refresh($)
    return next(e)
  })

  // Dictation: stop playback when the key bound to voice:pushToTalk is
  // pressed at the prompt (whatever key that is). Holding the key repeats
  // it, so send at most one stop per second.
  on('ui.key', ($, e, next) => {
    if (e.action === 'voice:pushToTalk') {
      const now = Date.now()
      if (now - lastStop > 1000) {
        lastStop = now
        void engine($, ['stop']).catch(() => undefined)
      }
    }
    return next(e)
  })
}
