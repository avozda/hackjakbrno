import type { TrayMatch } from './api';
import { getLang, t } from './i18n';
import { DISHES } from './i18n/dishes';

// Turns server/kitchen data into what a nurse or patient should read: short, no jargon.

// The kitchen's recipe name as a dish name. In English / Ukrainian from locales/dishes.csv;
// in Czech, and for a dish the sheet doesn't know yet, the kitchen's own name cleaned up:
// '*CHLEB_chléb 0,12' -> 'Chléb 0,12'; '*brambory vařené N' -> 'Brambory vařené'.
export function dishName(raw: string): string {
  const lang = getLang();
  const translated = lang === 'cs' ? undefined : DISHES[lang][raw.trim()];
  if (translated) return translated;
  let s = raw.replace(/^[*\s]+/, '').trim();
  const prefix = s.split('_', 1)[0];
  if (s.includes('_') && prefix === prefix.toUpperCase()) s = s.slice(prefix.length + 1);
  // trailing kitchen diet codes: "N", "D", "N + D", "D-DIA", "- N", "N DIA", "d.3,9,BLP"
  s = s.replace(/(\s*[-+]?\s*\b(N|D|DIA|D-DIA|BLP)\b)+\s*$/g, '').replace(/\s+d\.[\d,]+(,\s*\w+)*\s*$/i, '').replace(/[\s\-+]+$/, '');
  return s ? s[0].toUpperCase() + s.slice(1) : raw;
}

// '2026-11-23' -> '23. 11.'
export function shortDate(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? '');
  return m ? `${Number(m[3])}. ${Number(m[2])}.` : (iso ?? '');
}

// One short sentence for any failure (in the app's language); details go to the console, not the screen.
export function friendlyError(e: unknown): string {
  const raw = e instanceof Error ? e.message : String(e);
  console.warn('error shown to user:', raw);
  if (/network request failed|failed to fetch|timed out|timeout/i.test(raw)) return t('error.offline');
  if (/still being read/i.test(raw)) return t('error.stillReading');
  if (/not matched to menu/i.test(raw)) return t('error.notMatched');
  if (/taking too long/i.test(raw)) return t('error.slow');
  if (/HTTP 404/.test(raw)) return t('error.notFound');
  if (/HTTP 4\d\d/.test(raw)) return t('error.unprocessable');
  if (/^[^a-zA-Z]*[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽА-ЩЬЮЯЄІЇҐ][^.]*\.$/.test(raw) && !/HTTP|Error/.test(raw)) return raw; // already ours
  return t('error.generic');
}

// Why a tray photo cannot be used as it is (null = fine). `retake` = a new photo is the fix.
export function trayIssue(tray: TrayMatch): { title: string; retake: boolean } | null {
  if (tray.ok) return null;
  const w = tray.warnings.join(' | ');
  if (/disagree|plate looks like/i.test(w)) return { title: t('tray.mismatch'), retake: true };
  if (/no menu entry/i.test(w)) return { title: t('tray.notInMenu'), retake: false };
  return { title: t('tray.unreadable'), retake: true };
}
