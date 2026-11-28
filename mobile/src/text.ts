import type { TrayMatch } from './api';

// Turns server/kitchen data into what a nurse or patient should read: short, Czech, no jargon.

// '*CHLEB_chléb 0,12' -> 'Chléb 0,12'; '*brambory vařené N' -> 'Brambory vařené'.
export function dishName(raw: string): string {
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

// One short Czech sentence for any failure; details go to the console, not the screen.
export function friendlyError(e: unknown): string {
  const raw = e instanceof Error ? e.message : String(e);
  console.warn('error shown to user:', raw);
  if (/network request failed|failed to fetch|timed out|timeout/i.test(raw)) return 'Bez připojení. Zkuste to znovu.';
  if (/still being read/i.test(raw)) return 'Foto před jídlem se ještě zpracovává. Zkuste to za chvíli.';
  if (/not matched to menu/i.test(raw)) return 'U fotky před jídlem chybí jídlo z jídelníčku. Vyfoťte podnos znovu i se štítkem.';
  if (/taking too long/i.test(raw)) return 'Trvá to déle než obvykle. Zkuste to za chvíli.';
  if (/HTTP 404/.test(raw)) return 'Záznam nenalezen.';
  if (/HTTP 4\d\d/.test(raw)) return 'Fotku se nepodařilo zpracovat. Vyfoťte ji znovu.';
  if (/^[^a-zA-Z]*[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][^.]*\.$/.test(raw) && !/HTTP|Error/.test(raw)) return raw; // already ours
  return 'Něco se nepovedlo. Zkuste to znovu.';
}

// Why a tray photo cannot be used as it is (null = fine). `retake` = a new photo is the fix.
export function trayIssue(tray: TrayMatch): { title: string; retake: boolean } | null {
  if (tray.ok) return null;
  const w = tray.warnings.join(' | ');
  if (/disagree|plate looks like/i.test(w)) return { title: 'Štítek a jídlo nesedí. Vyfoťte znovu.', retake: true };
  if (/no menu entry/i.test(w)) return { title: 'Jídlo ze štítku není v jídelníčku.', retake: false };
  return { title: 'Štítek nejde přečíst. Vyfoťte znovu i se štítkem.', retake: true };
}
