import { expect, test } from 'claude-code/testing'

// What the engine was asked to do: its arguments and stdin, per process run.
function record(on: any) {
  const calls: { args: string[]; stdin?: string }[] = []
  on('process.run', (_: any, e: any) => {
    // argv: sh -c <script> <bundled engine> ...args
    calls.push({ args: e.argv.slice(4), stdin: e.init?.stdin })
    return { value: { exitCode: 0, stdout: '', stderr: '' } }
  })
  on('turn.complete', (_: any, e: any) => ({ text: e.answer }))
  return calls
}

const turn = (answer: string, extra = {}) =>
  ({
    turnId: 't1',
    answer,
    reason: 'answer',
    isAborted: false,
    durationMs: 1,
    ...extra,
  }) as any

const REPLAYS = [
  ['tts-replay', '', 'replay'],
  ['tts', 'replay', 'replay'],
  ['tts-stop-or-replay', '', 'stop-or-replay'],
] as const

for (const [command, args, sub] of REPLAYS) {
  test(`/${command} ${args} hands this session's reply to the engine`, async ($, on) => {
    const calls = record(on)
    await $.turn.complete(turn('My own reply.'))
    await $.turn.complete(turn('A subagent report.', { agentId: 'a1' }))
    await $.command.run({ command, args } as any)

    const replay = calls.find(c => c.args[0] === sub)
    expect(replay?.args).toEqual([sub, '--stdin'])
    expect(replay?.stdin).toBe('My own reply.')
  })

  test(`/${command} ${args} sends nothing before the first reply`, async ($, on) => {
    const calls = record(on)
    await $.command.run({ command, args } as any)

    const replay = calls.find(c => c.args[0] === sub)
    expect(replay?.args).toEqual([sub, '--stdin'])
    expect(replay?.stdin).toBe('')
  })
}

// A saved value holds at most 100,000 characters, escapes included.
test('a very long reply replays its own beginning, not the previous reply', async ($, on) => {
  const calls = record(on)
  await $.turn.complete(turn('The previous reply.'))
  await $.turn.complete(turn('Long "line".\n'.repeat(20_000)))
  await $.command.run({ command: 'tts-replay', args: '' } as any)

  const replay = calls.find(c => c.args[0] === 'replay')
  expect(replay?.stdin?.startsWith('Long "line".')).toBe(true)
})
