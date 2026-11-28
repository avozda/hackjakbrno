// Development only: makes the app's requests to the api behave like a bad hospital network, to see
// how screens cope (debug menu → Síť). Off in production builds and by default. Photos shown with
// <Image> load outside this, so only api calls are affected.

export type NetMode = 'normal' | 'slow' | 'flaky' | 'hospital' | 'hang' | 'offline';

export const NET_MODES: Record<NetMode, string> = {
  normal: 'Normální',
  slow: 'Pomalá (2–6 s)',
  flaky: 'Výpadky (40 % selže)',
  hospital: 'Nemocniční Wi-Fi (1–8 s, 25 % selže)',
  hang: 'Zaseknutý požadavek (30 s, pak chyba)',
  offline: 'Offline',
};

let mode: NetMode = 'normal';
export const getNetMode = () => mode;
export const setNetMode = (m: NetMode) => {
  mode = m;
};

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const between = (a: number, b: number) => a + Math.random() * (b - a);
// The same error React Native's fetch throws without a connection, so the app's handling is real.
const dropped = () => new TypeError('Network request failed');

export async function simulatedFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  if (!__DEV__ || mode === 'normal') return fetch(input, init);
  switch (mode) {
    case 'offline':
      await wait(300);
      throw dropped();
    case 'slow':
      await wait(between(2000, 6000));
      break;
    case 'flaky':
      await wait(between(200, 1200));
      if (Math.random() < 0.4) throw dropped();
      break;
    case 'hospital':
      await wait(between(1000, 8000));
      if (Math.random() < 0.25) throw dropped();
      break;
    case 'hang':
      await wait(30000);
      throw dropped();
  }
  return fetch(input, init);
}
