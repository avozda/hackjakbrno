import { useEffect } from 'react';

import type { IntakeMeal, Patient } from '../../api';

// Ways for debug actions to reach into a mounted screen. A screen registers a hook with
// useDebugHook(name, fn); while it is not mounted the hook is undefined.
export type DebugHooks = {
  restart?: () => void; // App: re-read storage and remount the views (no JS reload)
  openPatient?: (patient: Patient) => void; // nurse view: show this patient as if their wristband was scanned
  addMeal?: (meal: IntakeMeal) => void; // patient view: put a meal at the top of "Moje jídla"
};

export const debugHooks: DebugHooks = {};

export function useDebugHook<K extends keyof DebugHooks>(name: K, fn: NonNullable<DebugHooks[K]>) {
  useEffect(() => {
    debugHooks[name] = fn;
    return () => {
      if (debugHooks[name] === fn) delete debugHooks[name];
    };
  }, [name, fn]);
}
