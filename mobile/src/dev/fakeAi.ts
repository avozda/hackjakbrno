// Headers for fake-ai test meals (app/tray/fake_ai.py). The key comes from mobile/.env.local
// (EXPO_PUBLIC_FAKE_AI_KEY, git-ignored) and is sent only by development builds; the server
// refuses fake requests without it once FAKE_AI_KEY is set there.
const KEY = __DEV__ ? (process.env.EXPO_PUBLIC_FAKE_AI_KEY ?? '').trim() : '';

export function fakeAiHeaders(extra: Record<string, string> = {}): Record<string, string> {
  return { 'X-Fake-AI': '1', ...(KEY ? { 'X-Fake-AI-Key': KEY } : {}), ...extra };
}

// What /health says, as a message for the debug menu (null: fine).
export function fakeAiProblem(health: { fake_ai?: boolean; fake_ai_key?: boolean }): string | null {
  if (!health.fake_ai) return 'Server neumí testovací jídla (ALLOW_FAKE_AI=0).';
  if (health.fake_ai_key && !KEY) return 'Server chce klíč: dej EXPO_PUBLIC_FAKE_AI_KEY do mobile/.env.local a restartuj Expo.';
  return null;
}
