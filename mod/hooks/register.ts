import type { EngineInterface, Register } from 'claude-code'

// Thin UI layer over the speak.py engine. Every action shells out to it, so
// the engine stays usable on its own (`tts ...` in a terminal).
// Override the engine path with CLAUDE_TTS_ENGINE.
const ENGINE_SH =
  'exec python3 "${CLAUDE_TTS_ENGINE:-$HOME/.claude/tts/speak.py}" "$@"'

type Status = { enabled: boolean; speed: number; voice: string }

const USAGE = [
  '/tts                 show status',
  '/tts on | off | toggle',
  '/tts stop            stop reading (also: /tts-stop, your hotkey)',
  '/tts speed 1.5       set speed (0.25 to 4)',
  '/tts voice af_bella  set voice (blends: af_sky+af_bella)',
  '/tts voices          list voices',
  '/tts say <text>      speak some text',
].join('\n')

async function engine($: EngineInterface, args: string[]) {
  const r = await $.process.run(['sh', '-c', ENGINE_SH, 'tts', ...args], {
    timeoutMs: 10_000,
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
      argumentHint: '[on|off|toggle|stop|speed N|voice ID|voices|say TEXT]',
      immediate: true,
    })
    await $.command.register({
      name: 'tts-stop',
      description: 'Stop reading the reply aloud',
      immediate: true,
    })
    void refresh($)
    return next(e)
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
    } else if (['on', 'off', 'toggle', 'stop', 'speed', 'voice', 'voices', 'say'].includes(sub)) {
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
  on('prompt.submit', async ($, e, next) => {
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
