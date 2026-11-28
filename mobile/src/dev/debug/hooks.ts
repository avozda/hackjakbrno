import { useEffect } from 'react';

import type { Patient } from '../../api';

// Ways for debug actions to reach into a mounted screen. A screen registers a hook with
// useDebugHook(name, fn); while it is not mounted the hook is undefined.
export type DebugHooks = {
  openPatient?: (patient: Patient) => void; // nurse view: show this patient as if their wristband was scanned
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
