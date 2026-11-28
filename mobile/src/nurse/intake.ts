import { useEffect, useState } from 'react';

import { getIntake, getOpenTray, type IntakeMeal, type IntakeSummary, type OpenTray } from '../api';

export const KJ_PER_KCAL = 4.184;
export const LOW_PERCENT = 50; // a meal at or under this share of the served energy is flagged
// Server rule (app/api/leftovers.py): 2 of the last 3 meals at or under LOW_PERCENT.
export const LOW_RULE = `Pod ${LOW_PERCENT} % u 2 ze 3 posledních jídel`;

// Newest first; older servers only send the last 3.
export const mealsNewestFirst = (intake: IntakeSummary | null): IntakeMeal[] => intake?.meals ?? intake?.recent_meals ?? [];

// Loads the patient's intake summary and open tray (before photo waiting for an after photo).
export function usePatientData(patientId: string) {
  const [intake, setIntake] = useState<IntakeSummary | null>(null);
  const [openTray, setOpenTray] = useState<OpenTray | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    Promise.all([getIntake(patientId), getOpenTray(patientId)])
      .then(([i, o]) => {
        if (!alive) return;
        setIntake(i);
        setOpenTray(o);
      })
      .catch((e) => {
        console.warn('patient data failed', e);
        if (alive) setError('Data se nepodařilo načíst.');
      });
    return () => {
      alive = false;
    };
  }, [patientId]);

  return { intake, openTray, error, loading: !intake && !error };
}

const dayFormat = new Intl.DateTimeFormat('cs-CZ', { weekday: 'short', day: 'numeric', month: 'numeric' });
const timeFormat = new Intl.DateTimeFormat('cs-CZ', { hour: '2-digit', minute: '2-digit' });

export const formatDay = (iso: string) => dayFormat.format(new Date(iso));
export const formatTime = (iso: string) => timeFormat.format(new Date(iso));
export const isToday = (iso: string) => new Date(iso).toDateString() === new Date().toDateString();
