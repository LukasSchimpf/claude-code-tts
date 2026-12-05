import type { EngineInterface, Register } from 'claude-code'

// The mod wires the engine (engine/speak.py, shipped in this plugin) into
// Claude Code. Every action shells out to it, so the engine stays usable on
// its own (`tts ...` in a terminal). CLAUDE_TTS_ENGINE overrides its path.
// $0 is the bundled engine's path, passed as sh's first argument.
const ENGINE_SH = 'exec python3 "${CLAUDE_TTS_ENGINE:-$0}" "$@"'

type Status = { enabled: boolean; speed: number; voice: string }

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

function describe(s: Status): string {
  if (!s.enabled) return '🔇 TTS off'
  const speed = s.speed === 1 ? '' : ` · ${s.speed}×`
  return `🔊 TTS on${speed} · ${s.voice}`
}

async function refresh($: EngineInterface): Promise<string> {
  try {
    const r = await engine($, ['status', '--json'])
    const line = describe(JSON.parse(r.out) as Status)
    $.ui.status(line)
    return line
  } catch {
    const line = '⚠ TTS engine not found (set CLAUDE_TTS_ENGINE)'
    $.ui.status(line)
    return line
  }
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
    void refresh($)
    return next(e)
  })

  on('command.run', { command: 'tts-stop-or-replay' }, async $ => {
    const r = await engine($, ['stop-or-replay'])
    const icon = r.out.endsWith('stopped') ? '⏹' : '🔁'
    return { text: r.ok ? `${icon} ${r.out}` : r.out, isTextDisplayOnly: true }
  })

  on('command.run', { command: 'tts-replay' }, async $ => {
    const r = await engine($, ['replay'])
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
      const r = await engine($, args)
      const line = await refresh($)
      text = !r.ok ? `tts ${sub}: ${r.out}` : sub === 'voices' ? r.out : line
    } else {
      text = `Unknown: ${sub}\n${USAGE}`
    }
    return { text, isTextDisplayOnly: true }
  })

  // Keep the indicator honest when the config is changed outside the mod
  // (e.g. `! tts speed 1.2` or editing config.json).
  // Read the finished reply aloud. The engine detaches its player and
  // returns at once, so this never holds Claude Code up.
  on('classic.Stop', ($, e, next) => {
    const text = e.last_assistant_message
    if (text) {
      void engine($, ['hook'], JSON.stringify({ last_assistant_message: text }))
        .catch(() => undefined)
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
