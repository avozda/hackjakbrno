import { useCallback, useEffect, useState } from 'react';

import { getIntake, getOpenTray, type IntakeMeal, type IntakeSummary, type OpenTray } from '../api';
import { friendlyError } from '../text';

export const KJ_PER_KCAL = 4.184;
export const LOW_PERCENT = 50; // a meal at or under this share of the served energy is flagged
// Server rule (app/api/leftovers.py): 2 of the last 3 meals at or under LOW_PERCENT.
export const LOW_RULE = `Pod ${LOW_PERCENT} % u 2 ze 3 posledních jídel`;

// Confirmed Observations move from 'preliminary' -> 'final' -> 'amended' on re-edit.
export const isConfirmedStatus = (status: string): boolean => status === 'final' || status === 'amended';

// Newest first; older servers only send the last 3.
export const mealsNewestFirst = (intake: IntakeSummary | null): IntakeMeal[] => intake?.meals ?? intake?.recent_meals ?? [];

export type PatientData = {
  intake: IntakeSummary | null;
  openTray: OpenTray | null; // before photo waiting for its after photo
  error: string | null;
  loading: boolean; // first load, nothing to show yet
  refreshing: boolean; // reloading while the old data stays on screen
  reload: () => void;
};

// One load shared by the nurse's tabs; the old data stays visible during a reload.
export function usePatientData(patientId: string | null): PatientData {
  const [intake, setIntake] = useState<IntakeSummary | null>(null);
  const [openTray, setOpenTray] = useState<OpenTray | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    setIntake(null);
    setOpenTray(null);
    setError(null);
  }, [patientId]);

  useEffect(() => {
    if (!patientId) return;
    let alive = true;
    setPending(true);
    Promise.all([getIntake(patientId), getOpenTray(patientId)])
      .then(([i, o]) => {
        if (!alive) return;
        setIntake(i);
        setOpenTray(o);
        setError(null);
      })
      .catch((e) => alive && setError(friendlyError(e)))
      .finally(() => alive && setPending(false));
    return () => {
      alive = false;
    };
  }, [patientId, tick]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { intake, openTray, error, loading: pending && !intake, refreshing: pending && !!intake, reload };
}

const dayFormat = new Intl.DateTimeFormat('cs-CZ', { weekday: 'short', day: 'numeric', month: 'numeric' });
const timeFormat = new Intl.DateTimeFormat('cs-CZ', { hour: '2-digit', minute: '2-digit' });

export const formatDay = (iso: string) => dayFormat.format(new Date(iso));
export const formatTime = (iso: string) => timeFormat.format(new Date(iso));
export const isToday = (iso: string) => new Date(iso).toDateString() === new Date().toDateString();
