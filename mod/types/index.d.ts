export type Reply = string

declare module 'claude-code' {
  interface PluginState {
    tts: { reply: Reply }
  }
}
