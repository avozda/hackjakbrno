import { Button, Chip, Typography } from 'heroui-native';
import { useState, type ReactNode } from 'react';
import { View } from 'react-native';

import { resolvePatient, uploadAfterPhoto, uploadPlatePhoto, waitForTray, type Patient } from '../../api';
import { API_URL } from '../../config';
import { addRecentPatient, saveIntroSeen, savePairedPatient, saveRole } from '../../storage';
import { devServer } from '../DevBridge';
import { fakeAiHeaders, fakeAiProblem } from '../fakeAi';
import { debugHooks } from './hooks';
import { pick, samplePair } from './samples';

// A simulated hospital stay: a new test patient with N days of meals on the real server, dated in
// the past (X-Fake-At) and without the vision model (X-Fake-AI), so the overview, meal list, chart,
// low-intake warning and the recent list can be seen as they look after a week or two.
// Server needs ALLOW_FAKE_AI and the X-Fake-At support (app/api/main.py).

const DAYS = [1, 3, 7, 14] as const;
const PLANS = {
  three: { label: '3 jídla denně', slots: [['Sn', 8, 0], ['Ob', 12, 0], ['Ve', 18, 0]] },
  lunches: { label: '5 obědů denně', slots: [['Ob', 11, 0], ['Ob', 11, 30], ['Ob', 12, 0], ['Ob', 12, 30], ['Ob', 13, 0]] },
} as const;
const COURSES = { good: 'Jí dobře', low: 'Jí málo', worse: 'Zhoršuje se' } as const;
const LAST = { normal: 'Normální', 'different-tray': 'Jiný podnos', unsure: 'Nejistá položka', waiting: 'Čeká na foto po' } as const;

type Plan = keyof typeof PLANS;
type Course = keyof typeof COURSES;
type Last = keyof typeof LAST;
type Meal = { meal: string; at: Date; left: number[]; flags?: string; afterPhoto: boolean };

// Share left per dish (0 = all eaten), by course and how far into the stay (0..1).
function leftovers(course: Course, progress: number): number[] {
  return Array.from({ length: 6 }, () => {
    if (course === 'good') return pick([0, 0, 0, 0.1, 0.25]);
    if (course === 'low') return pick([0.5, 0.75, 0.75, 1]);
    return Math.min(1, Math.max(0, progress * 0.9 + (Math.random() - 0.5) * 0.3)); // worse: from eating to leaving it
  }).map((x) => Math.round(x * 100) / 100);
}

function plan(days: number, which: Plan, course: Course, last: Last): Meal[] {
  const now = new Date();
  const meals: Meal[] = [];
  for (let d = days - 1; d >= 0; d--) {
    for (const [meal, h, m] of PLANS[which].slots) {
      const at = new Date(now);
      at.setDate(now.getDate() - d);
      at.setHours(h, m, 0, 0);
      if (at > now) continue; // today only up to now
      meals.push({ meal, at, left: [], afterPhoto: true });
    }
  }
  meals.forEach((x, i) => (x.left = leftovers(course, meals.length > 1 ? i / (meals.length - 1) : 1)));
  const end = meals[meals.length - 1];
  if (end && last === 'waiting') end.afterPhoto = false;
  else if (end && last !== 'normal') end.flags = last;
  return meals;
}

async function send(meal: Meal, patient: Patient, base: string): Promise<void> {
  const pair = await samplePair(base);
  const fake = fakeAiHeaders({ 'X-Fake-Tag': `3/${meal.meal}/*` });
  const before = await uploadPlatePhoto(patient.patient_id, { uri: pair.before.uri }, fake);
  const tray = await waitForTray(before.document_reference_id, undefined, { intervalMs: 700 });
  if (!tray.result?.ok) throw new Error(`štítek ${meal.meal} nepřečten`);
  if (!meal.afterPhoto) return;
  await uploadAfterPhoto(before.document_reference_id, { uri: pair.after.uri }, {
    ...fake,
    'X-Fake-At': meal.at.toISOString(),
    'X-Fake-Left': meal.left.join(','),
    ...(meal.flags ? { 'X-Fake-Flags': meal.flags } : {}),
  });
}

export function StayForm({ role, close }: { role: 'nurse' | 'patient' | null; close: () => void }) {
  const [days, setDays] = useState<number>(7);
  const [which, setWhich] = useState<Plan>('three');
  const [course, setCourse] = useState<Course>('worse');
  const [last, setLast] = useState<Last>('normal');
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function run() {
    const base = devServer();
    if (!base) return setStatus('Neznám adresu dev serveru.');
    setBusy(true);
    try {
      const health = (await (await fetch(`${API_URL}/health`)).json()) as { fake_ai?: boolean; fake_ai_key?: boolean; fake_stay?: boolean };
      const problem = fakeAiProblem(health);
      if (problem) throw new Error(problem);
      if (!health.fake_stay) throw new Error('Server ještě neumí zpětné datum jídel (X-Fake-At): čeká na nasazení mainu na Railway.');
      const patient = await resolvePatient(Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join(''));
      const meals = plan(days, which, course, last);
      let done = 0;
      const failed: string[] = [];
      setStatus(`Pacient …${patient.code.slice(-4)}: 0 / ${meals.length} jídel`);
      // In order (so the newest meal is the last one), three at a time.
      for (let i = 0; i < meals.length; i += 3) {
        await Promise.all(
          meals.slice(i, i + 3).map((m) =>
            send(m, patient, base)
              .catch((e) => failed.push(String(e?.message ?? e)))
              .finally(() => setStatus(`Pacient …${patient.code.slice(-4)}: ${++done} / ${meals.length} jídel`)),
          ),
        );
      }
      const note = failed.length ? `\nNepovedlo se ${failed.length}: ${failed.slice(0, 3).join('; ')}` : '';
      setStatus(`Hotovo: pacient …${patient.code.slice(-4)}, ${meals.length} jídel. Odhady se na serveru dopočítají za pár vteřin.${note}`);
      if (role === 'patient') {
        await savePairedPatient(patient);
        await saveRole('patient');
        await saveIntroSeen();
        debugHooks.restart?.();
        close();
      } else {
        await addRecentPatient(patient);
        debugHooks.openPatient?.(patient);
        close();
      }
    } catch (e) {
      setStatus(`Chyba: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <View className="gap-3">
      <Typography type="body-sm" color="muted">
        Založí nového testovacího pacienta a pošle mu jídla se zpětným datem (bez AI). Sestra ho pak má otevřeného, pacient spárovaného.
      </Typography>
      <Row label="Pobyt">
        {DAYS.map((d) => (
          <Pick key={d} on={d === days} onPress={() => setDays(d)}>{`${d} ${d === 1 ? 'den' : d < 5 ? 'dny' : 'dní'}`}</Pick>
        ))}
      </Row>
      <Row label="Jídla">
        {(Object.keys(PLANS) as Plan[]).map((p) => (
          <Pick key={p} on={p === which} onPress={() => setWhich(p)}>{PLANS[p].label}</Pick>
        ))}
      </Row>
      <Row label="Průběh">
        {(Object.keys(COURSES) as Course[]).map((c) => (
          <Pick key={c} on={c === course} onPress={() => setCourse(c)}>{COURSES[c]}</Pick>
        ))}
      </Row>
      <Row label="Poslední jídlo">
        {(Object.keys(LAST) as Last[]).map((l) => (
          <Pick key={l} on={l === last} onPress={() => setLast(l)}>{LAST[l]}</Pick>
        ))}
      </Row>
      <Button onPress={run} isDisabled={busy}>
        {busy ? 'Posílám…' : 'Simulovat pobyt'}
      </Button>
      {status && <Typography type="body-sm">{status}</Typography>}
    </View>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <View className="gap-1.5">
      <Typography type="body-sm" weight="semibold">
        {label}
      </Typography>
      <View className="flex-row flex-wrap gap-2">{children}</View>
    </View>
  );
}

function Pick({ on, onPress, children }: { on: boolean; onPress: () => void; children: string }) {
  return (
    <Chip variant={on ? 'primary' : 'secondary'} color={on ? 'accent' : 'default'} onPress={onPress}>
      {children}
    </Chip>
  );
}
