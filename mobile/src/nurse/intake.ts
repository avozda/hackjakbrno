import { useCallback, useEffect, useState } from 'react';

import { getIntake, getOpenTray, type IntakeMeal, type IntakeSummary, type OpenTray } from '../api';
import { locale, t } from '../i18n';
import { friendlyError } from '../text';

export const KJ_PER_KCAL = 4.184;
export const LOW_PERCENT = 50; // a meal at or under this share of the served energy is flagged
// Server rule (app/api/leftovers.py): 2 of the last 3 meals at or under LOW_PERCENT.
export const lowRule = () => t('nurse.lowRule', { percent: LOW_PERCENT });

// Colour of an eaten share (0-100 %) in tiers: very low, low (the warning line), most, nearly all.
// No green in the app: a bar is the brand red when enough was eaten and grey when it was low.
// Bars use `bar`; numbers use `text` (only the low tiers are coloured, so text
// stays readable). The number is always shown next to the colour, so it doesn't rely on hue alone.
export type IntakeTier = 'veryLow' | 'low' | 'most' | 'all';
export function intakeTier(percent: number | null | undefined): IntakeTier | null {
  if (percent == null) return null;
  if (percent <= LOW_PERCENT / 2) return 'veryLow';
  if (percent <= LOW_PERCENT) return 'low';
  if (percent < 80) return 'most';
  return 'all';
}
const BAR: Record<IntakeTier, string> = { veryLow: 'bg-muted', low: 'bg-muted', most: 'bg-accent', all: 'bg-accent' };
const TEXT: Record<IntakeTier, string> = { veryLow: 'text-danger', low: 'text-warning', most: '', all: '' };
export const intakeBar = (percent: number | null | undefined) => BAR[intakeTier(percent) ?? 'veryLow'];
export const intakeText = (percent: number | null | undefined) => TEXT[intakeTier(percent) ?? 'all'];
export const intakeChip = (percent: number | null | undefined): 'danger' | 'warning' | 'default' => {
  const tier = intakeTier(percent);
  return tier === 'veryLow' ? 'danger' : tier === 'low' ? 'warning' : 'default';
};

// Newest first; older servers only send the last 3.
export const mealsNewestFirst = (intake: IntakeSummary | null): IntakeMeal[] => intake?.meals ?? intake?.recent_meals ?? [];

export type PatientData = {
  intake: IntakeSummary | null;
  openTray: OpenTray | null; // before photo waiting for its after photo
  error: string | null;
  loading: boolean; // first load, nothing to show yet
  refreshing: boolean; // reloading while the old data stays on screen
  reload: () => void;
  // Background check (e.g. waiting for a just-sent meal): no refresh indicator, and the screen
  // only re-renders when the data actually changed.
  reloadQuietly: () => void;
};

// One load shared by the nurse's tabs; the old data stays visible during a reload.
export function usePatientData(patientId: string | null): PatientData {
  const [intake, setIntake] = useState<IntakeSummary | null>(null);
  const [openTray, setOpenTray] = useState<OpenTray | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [tick, setTick] = useState({ n: 0, quiet: false });

  useEffect(() => {
    setIntake(null);
    setOpenTray(null);
    setError(null);
  }, [patientId]);

  useEffect(() => {
    if (!patientId) return;
    let alive = true;
    const { quiet } = tick;
    if (!quiet) setPending(true);
    Promise.all([getIntake(patientId), getOpenTray(patientId)])
      .then(([i, o]) => {
        if (!alive) return;
        setIntake((old) => (quiet && same(old, i) ? old : i));
        setOpenTray((old) => (quiet && same(old, o) ? old : o));
        setError(null);
      })
      .catch((e) => alive && !quiet && setError(friendlyError(e)))
      .finally(() => alive && setPending(false)); // also ends a visible reload this one replaced
    return () => {
      alive = false;
    };
  }, [patientId, tick]);

  const reload = useCallback(() => setTick((t) => ({ n: t.n + 1, quiet: false })), []);
  const reloadQuietly = useCallback(() => setTick((t) => ({ n: t.n + 1, quiet: true })), []);
  return { intake, openTray, error, loading: pending && !intake, refreshing: pending && !!intake, reload, reloadQuietly };
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

// Formats follow the app's language; built once per language.
const formats = new Map<string, Intl.DateTimeFormat>();
function format(kind: 'day' | 'time' | 'weekday'): Intl.DateTimeFormat {
  const id = `${locale()}/${kind}`;
  let f = formats.get(id);
  if (!f) {
    const options: Intl.DateTimeFormatOptions =
      kind === 'day' ? { weekday: 'short', day: 'numeric', month: 'numeric' } : kind === 'time' ? { hour: '2-digit', minute: '2-digit' } : { weekday: 'short' };
    f = new Intl.DateTimeFormat(locale(), options);
    formats.set(id, f);
  }
  return f;
}

export const formatDay = (iso: string) => format('day').format(new Date(iso));
export const formatTime = (iso: string) => format('time').format(new Date(iso));
export const formatWeekday = (iso: string) => format('weekday').format(new Date(iso));
export const isToday = (iso: string) => new Date(iso).toDateString() === new Date().toDateString();
