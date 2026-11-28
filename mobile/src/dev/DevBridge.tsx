import Constants from 'expo-constants';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { DevSettings, Dimensions, Pressable, Text, View } from 'react-native';
import { captureScreen } from 'react-native-view-shot';

import { resolvePatient } from '../api';
import { runBack } from '../backGesture';
import { capturePlatePhoto } from '../photo';
import { getLang, setLang } from '../i18n';
import { loadPairedPatient, loadRecentPatients, loadRole, saveIntroSeen, saveRole } from '../storage';
import { debugHooks } from './debug/hooks';
import { FIXTURES } from './fixtures';

// Development only: lets someone at the PC see the app running on this phone. The app polls the
// Metro dev server (metro.config.js) for a command and uploads screenshots of itself:
//   {"action":"shot","name":"x"}             screenshot of whatever is on screen
//   {"action":"gallery","only":["02-…"]}     show each sample screen (fixtures.tsx) and shoot it
//   {"action":"show","name":"04-…"}          keep one sample screen up (scrollable) until {"action":"hide"}
//   {"action":"tour","only":[…]}           sample screens one by one, tap right = next, left third = back, loops until hide
//   {"action":"reload"}                       reload the app (when Fast Refresh has disconnected)
//   {"action":"role","name":"nurse"}          switch the view (nurse / patient), skip language + intro, remount
//   {"action":"openPatient","name":"<code>"}   nurse view: open the patient with this wristband code
//   {"action":"camera"}                       open the tray camera (with the first-photo guide if not seen yet)
//   {"action":"state"}                        what this phone has stored (role, paired patient, recent list) as .dev-shots/state.jpg (JSON)
//   {"action":"back"}                         what the edge swipe / Android back does (src/backGesture.tsx)
// Nothing here runs in a production build (App.tsx only mounts it when __DEV__).
type Command = {
  action?: 'shot' | 'gallery' | 'reload' | 'show' | 'hide' | 'tour' | 'role' | 'openPatient' | 'back' | 'camera' | 'state';
  name?: string;
  only?: string[];
};

export function devServer(): string | null {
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
  const [tour, setTour] = useState<{ names: string[]; at: number } | null>(null);
  const running = useRef(false);

  useEffect(() => {
    const base = devServer();
    if (!base) return;
    let alive = true;

    async function run(command: Command) {
      if (command.action === 'tour') {
        const names = FIXTURES.map((f) => f.name).filter((n) => !command.only || command.only.includes(n));
        setFixture(null);
        setTour(names.length ? { names, at: 0 } : null);
      } else if (command.action === 'show') {
        setTour(null);
        setFixture(FIXTURES.find((f) => f.name === command.name)?.element ?? null);
      } else if (command.action === 'hide') {
        setTour(null);
        setFixture(null);
      } else if (command.action === 'role' && (command.name === 'nurse' || command.name === 'patient')) {
        setLang(getLang()); // past the first-launch screens too: language, intro
        await saveIntroSeen();
        await saveRole(command.name);
        debugHooks.restart?.();
      } else if (command.action === 'openPatient' && command.name) {
        debugHooks.openPatient?.(await resolvePatient(command.name));
      } else if (command.action === 'camera') {
        capturePlatePhoto({ source: 'camera', title: 'Dev' }).catch(() => undefined); // resolves when it closes
      } else if (command.action === 'state') {
        const state = { role: await loadRole(), paired: await loadPairedPatient(), recent: await loadRecentPatients() };
        const ascii = JSON.stringify(state).replace(/[\u007f-\uffff]/g, (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, '0')}`);
        const data = btoa(ascii);
        await fetch(`${base}/__dev/shot`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'state', data }) });
      } else if (command.action === 'back') {
        runBack();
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

  const cover = { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 } as const;
  const tourName = tour?.names[tour.at];
  return (
    <View style={{ flex: 1 }}>
      {children}
      {tour && (
        <Pressable style={cover} onPress={(e) => {
            // left third goes back, the rest goes forward; both wrap around
            const step = e.nativeEvent.pageX < Dimensions.get('window').width / 3 ? -1 : 1;
            setTour({ names: tour.names, at: (tour.at + step + tour.names.length) % tour.names.length });
          }}>
          <View style={cover} pointerEvents="none">
            {FIXTURES.find((f) => f.name === tourName)?.element}
          </View>
          <Text style={{ position: 'absolute', top: 58, alignSelf: 'center', fontSize: 11, color: '#8a8a8a' }}>
            {tour.at + 1} / {tour.names.length} · {tourName}
          </Text>
        </Pressable>
      )}
      {fixture && <View style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 }}>{fixture}</View>}
    </View>
  );
}
