import Constants from 'expo-constants';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { DevSettings, View } from 'react-native';
import { captureScreen } from 'react-native-view-shot';

import { FIXTURES } from './fixtures';

// Development only: lets someone at the PC see the app running on this phone. The app polls the
// Metro dev server (metro.config.js) for a command and uploads screenshots of itself:
//   {"action":"shot","name":"x"}             screenshot of whatever is on screen
//   {"action":"gallery","only":["02-…"]}     show each sample screen (fixtures.tsx) and shoot it
//   {"action":"show","name":"04-…"}          keep one sample screen up (scrollable) until {"action":"hide"}
//   {"action":"reload"}                       reload the app (when Fast Refresh has disconnected)
// Nothing here runs in a production build (App.tsx only mounts it when __DEV__).
type Command = { action?: 'shot' | 'gallery' | 'reload' | 'show' | 'hide'; name?: string; only?: string[] };

function devServer(): string | null {
  const host = Constants.expoConfig?.hostUri;
  if (!host) return null;
  return `${/:\d+$/.test(host) ? 'http' : 'https'}://${host}`; // tunnel hosts have no port
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function shoot(base: string, name: string) {
  const data = await captureScreen({ format: 'jpg', quality: 0.7, result: 'base64' });
  await fetch(`${base}/__dev/shot`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, data }) });
}

export function DevBridge({ children }: { children: ReactNode }) {
  const [fixture, setFixture] = useState<ReactNode>(null);
  const running = useRef(false);

  useEffect(() => {
    const base = devServer();
    if (!base) return;
    let alive = true;

    async function run(command: Command) {
      if (command.action === 'show') {
        setFixture(FIXTURES.find((f) => f.name === command.name)?.element ?? null);
      } else if (command.action === 'hide') {
        setFixture(null);
      } else if (command.action === 'reload') {
        DevSettings.reload();
      } else if (command.action === 'shot') {
        await shoot(base!, command.name ?? 'screen');
      } else if (command.action === 'gallery') {
        const list = FIXTURES.filter((f) => !command.only || command.only.includes(f.name));
        for (const f of list) {
          if (!alive) break;
          setFixture(f.element);
          await wait(900); // let the screen render and settle
          await shoot(base!, f.name);
        }
        setFixture(null);
        await shoot(base!, '_gallery-done').catch(() => undefined);
      }
    }

    const timer = setInterval(async () => {
      if (running.current) return;
      running.current = true;
      try {
        const res = await fetch(`${base}/__dev/command`);
        const command = (await res.json()) as Command;
        if (command.action) await run(command);
      } catch {
        // dev server not reachable: try again on the next tick
      } finally {
        running.current = false;
      }
    }, 2000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);

  return (
    <View style={{ flex: 1 }}>
      {children}
      {fixture && <View style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 }}>{fixture}</View>}
    </View>
  );
}
