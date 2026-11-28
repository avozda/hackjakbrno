import AsyncStorage from '@react-native-async-storage/async-storage';
import { useSyncExternalStore } from 'react';

import { CS, STRINGS, type StringKey } from './strings';

// App texts in Czech, English and Ukrainian. The texts live in locales/strings.csv (the sheet),
// scripts/i18n.mjs turns it into ./strings.ts. The language is picked on the first screen and kept
// on the phone; a missing translation shows the Czech text.
export type Lang = 'cs' | 'en' | 'uk';
export type { StringKey };

// Each language under its own name, so everyone finds theirs.
export const LANGS: { code: Lang; name: string }[] = [
  { code: 'cs', name: 'Čeština' },
  { code: 'en', name: 'English' },
  { code: 'uk', name: 'Українська' },
];

const LOCALES: Record<Lang, string> = { cs: 'cs-CZ', en: 'en-GB', uk: 'uk-UA' };
const LANG_KEY = 'porce.lang';

const listeners = new Set<() => void>();

const isLang = (v: unknown): v is Lang => v === 'cs' || v === 'en' || v === 'uk';

export function tIn(lang: Lang, key: StringKey, params?: Record<string, string | number>): string {
  const text = STRINGS[lang][key] ?? CS[key];
  return params ? text.replace(/\{(\w+)\}/g, (m, name: string) => (name in params ? String(params[name]) : m)) : text;
}

export const t = (key: StringKey, params?: Record<string, string | number>) => tIn(current, key, params);

export const getLang = () => current;

// For Intl date/number formats.
export const locale = () => LOCALES[current];

// The phone's language when it is one of ours: the preselected choice on the first screen.
export function deviceLang(): Lang {
  const tag = Intl.DateTimeFormat().resolvedOptions().locale.toLowerCase();
  const code = tag.split('-')[0];
  if (code === 'sk') return 'cs';
  return isLang(code) ? code : 'en';
}

// Until a language is chosen (first launch) the app speaks the phone's language.
let current: Lang = deviceLang();

// null: nothing chosen yet (first launch).
export async function loadLang(): Promise<Lang | null> {
  const value = await AsyncStorage.getItem(LANG_KEY).catch(() => null);
  if (!isLang(value)) return null;
  current = value;
  listeners.forEach((l) => l());
  return value;
}

export function setLang(lang: Lang) {
  current = lang;
  listeners.forEach((l) => l());
  AsyncStorage.setItem(LANG_KEY, lang).catch((e) => console.warn('saving language failed', e));
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

// Re-renders on a language change. Used at the root, so the whole tree re-renders with the new texts.
export const useLang = () => useSyncExternalStore(subscribe, getLang);
