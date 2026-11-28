import AsyncStorage from '@react-native-async-storage/async-storage';
import { scanFromURLAsync } from 'expo-camera';
import Constants from 'expo-constants';
import { Directory, File, Paths } from 'expo-file-system';
import * as ImagePicker from 'expo-image-picker';
import type { ReactNode } from 'react';

import { isWristbandCode, resolvePatient, uploadAfterPhoto, uploadPlatePhoto, waitForTray } from '../../api';
import { API_URL } from '../../config';
import { loadPairedPatient, saveIntroSeen, savePairedPatient, saveRole, shortCode, type Role } from '../../storage';
import { devServer } from '../DevBridge';
import { FakeMealForm } from './FakeMealForm';
import { NetworkForm } from './NetworkForm';
import { debugHooks } from './hooks';
import { PatientQr } from './PatientQr';

// Debug menu entries. To add one, append an object to DEBUG_ACTIONS; sections show in first-seen order.
// `run` may return text or a component: it is shown at the top. `reload` restarts the app
// afterwards (soft: App re-reads storage and remounts, the JS app keeps running). `confirm` asks
// before running. `when` limits the entry to one view (the role saved on the phone).
export type DebugContext = { role: Role | null; close: () => void };

export type DebugAction = {
  section: string;
  title: string;
  description?: string;
  confirm?: string;
  reload?: boolean;
  when?: (ctx: DebugContext) => boolean;
  run: (ctx: DebugContext) => Promise<ReactNode | void> | ReactNode | void;
};

const APP_PREFIX = 'porce.';

async function appKeys(): Promise<string[]> {
  return (await AsyncStorage.getAllKeys()).filter((k) => k.startsWith(APP_PREFIX));
}

const pick = <T,>(list: T[]): T => list[Math.floor(Math.random() * list.length)];

// A random before/after pair from the repo (served by the Metro dev server, metro.config.js),
// downloaded to the phone's cache so it can be uploaded like a camera photo.
async function samplePair(base: string): Promise<{ name: string; before: File; after: File }> {
  const pairs = (await (await fetch(`${base}/__dev/samples`)).json()) as { before: string; after: string }[];
  if (!pairs.length) throw new Error('Dev server nemá žádné ukázkové fotky.');
  const pair = pick(pairs);
  const dir = new Directory(Paths.cache, 'debug-samples');
  dir.create({ idempotent: true, intermediates: true });
  const get = (kind: 'before' | 'after', name: string) =>
    File.downloadFileAsync(`${base}/__dev/sample/${kind}/${name}`, new File(dir, `${kind}-${name}`), { idempotent: true });
  return { name: pair.after.replace(/\.jpg$/, ''), before: await get('before', pair.before), after: await get('after', pair.after) };
}

// A random before/after pair through the real api for the paired patient. fakeAi: the api skips
// the vision model (X-Fake-AI, app/tray/fake_ai.py); the rest of the flow runs as usual.
async function sendTestMeal(fakeAi: boolean): Promise<string> {
  const patient = await loadPairedPatient();
  if (!patient) return 'Nejdřív spáruj náramek.';
  const base = devServer();
  if (!base) return 'Neznám adresu dev serveru.';
  if (fakeAi) {
    // An api without fake-ai support would ignore the header and call Gemini: check first.
    const health = (await (await fetch(`${API_URL}/health`)).json()) as { fake_ai?: boolean };
    if (!health.fake_ai) return 'Server zatím neumí testovací jídla bez AI (není nasazený, nebo ALLOW_FAKE_AI=0).';
  }
  const headers: Record<string, string> = fakeAi ? { 'X-Fake-AI': '1' } : {};
  const pair = await samplePair(base);
  const stored = await uploadPlatePhoto(patient.patient_id, { uri: pair.before.uri }, headers);
  const tray = await waitForTray(stored.document_reference_id, undefined, { intervalMs: fakeAi ? 700 : 2000 });
  const lines = [`Pár: ${pair.name}${fakeAi ? ' (bez AI)' : ''}`, `Foto před: DocumentReference/${stored.document_reference_id}`];
  if (tray.status === 'failed' || !tray.result?.ok || !tray.result.recipes.length) {
    lines.push('Štítek nepřečten, foto po se neposílá.', tray.error ?? '', ...(tray.result?.warnings ?? []));
    return lines.filter(Boolean).join('\n');
  }
  const meal = tray.result.tag.meal;
  lines.push(`Štítek: dieta ${tray.result.tag.diet}, ${meal}, ${tray.result.tag.date}`);
  lines.push(...tray.result.recipes.map((r) => `· ${r.name}`));
  const after = await uploadAfterPhoto(stored.document_reference_id, { uri: pair.after.uri }, headers);
  lines.push(`Foto po: DocumentReference/${after.document_reference_id} (zbytky se počítají na serveru)`);
  debugHooks.addMeal?.({
    at: new Date().toISOString(),
    energy_percent: null,
    protein_percent: null,
    status: 'preliminary',
    meal,
    before_document_reference_id: stored.document_reference_id,
    after_document_reference_id: after.document_reference_id,
  });
  return lines.join('\n');
}

function randomCode(): string {
  return Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join('');
}

export const DEBUG_ACTIONS: DebugAction[] = [
  {
    section: 'Síť',
    title: 'Simulovat špatnou síť',
    description: 'Pomalá, výpadková, nemocniční Wi-Fi, zaseknutá nebo offline; jen volání api',
    run: () => <NetworkForm />,
  },
  {
    section: 'Pacient',
    title: 'QR náramku',
    description: 'QR spárovaného pacienta: naskenuj ho druhým telefonem nebo ulož obrázek',
    when: ({ role }) => role === 'patient',
    run: async () => {
      const patient = await loadPairedPatient();
      return patient ? <PatientQr code={patient.code} /> : 'Žádný spárovaný náramek.';
    },
  },
  {
    section: 'Pacient',
    title: 'Poslat testovací jídlo (bez AI)',
    description: 'Náhodné fotky z repa, štítek z jídelníčku a zbytky náhodně, bez Gemini (pár vteřin)',
    when: ({ role }) => role === 'patient',
    run: () => sendTestMeal(true),
  },
  {
    section: 'Pacient',
    title: 'Poslat testovací jídlo (Gemini)',
    description: 'Totéž přes skutečné AI: stojí kredit Gemini (cca 1 min)',
    confirm: 'Pošle fotky do Gemini (4–6 volání, stojí kredit). Pokračovat?',
    when: ({ role }) => role === 'patient',
    run: () => sendTestMeal(false),
  },
  {
    section: 'Pacient',
    title: 'Přidat falešné jídlo',
    description: 'Vybereš jídlo a stav; jen v telefonu, na server nic nejde (zmizí po restartu)',
    when: ({ role }) => role === 'patient',
    run: () => {
      const add = debugHooks.addMeal;
      if (!add) return 'Nejdřív otevři domovskou obrazovku pacienta.';
      return <FakeMealForm onAdd={add} />;
    },
  },
  {
    section: 'Sestra',
    title: 'Nahrát QR z galerie',
    description: 'Otevře pacienta z uloženého obrázku QR, jako by se naskenoval náramek',
    when: ({ role }) => role === 'nurse',
    run: async ({ close }) => {
      const picked = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 1 });
      if (picked.canceled || !picked.assets[0]) return;
      const found = await scanFromURLAsync(picked.assets[0].uri, ['qr']);
      const code = found.map((r) => r.data.trim()).find(isWristbandCode);
      if (!code) return 'Na obrázku není QR náramku.';
      const open = debugHooks.openPatient;
      if (!open) return 'Nejdřív otevři pohled sestry.';
      open(await resolvePatient(code));
      close();
    },
  },
  {
    section: 'Data',
    title: 'Výchozí stav',
    description: 'Smaže vše uložené v telefonu (pohled, náramek, intro) a spustí appku znovu',
    confirm: 'Smazat všechna data appky v telefonu?',
    reload: true,
    run: async () => {
      await AsyncStorage.multiRemove(await appKeys());
    },
  },
  {
    section: 'Data',
    title: 'Odpárovat náramek',
    description: 'Pacientský pohled se znovu zeptá na náramek',
    reload: true,
    run: () => savePairedPatient(null),
  },
  {
    section: 'Data',
    title: 'Spárovat testovacího pacienta',
    description: 'Nový náhodný kód náramku, založí pacienta na serveru, přepne na pohled pacient',
    reload: true,
    run: async () => {
      const patient = await resolvePatient(randomCode());
      await savePairedPatient(patient);
      await saveRole('patient');
      await saveIntroSeen();
    },
  },
  {
    section: 'Data',
    title: 'Uložená data',
    description: 'Co má appka v telefonu uložené',
    run: async () => {
      const keys = await appKeys();
      if (!keys.length) return 'Nic uloženého (výchozí stav).';
      const pairs = await AsyncStorage.multiGet(keys);
      return pairs.map(([k, v]) => `${k}: ${v}`).join('\n');
    },
  },
  {
    section: 'Pohled',
    title: 'Sestra',
    reload: true,
    run: async () => {
      await saveIntroSeen();
      await saveRole('nurse');
    },
  },
  {
    section: 'Pohled',
    title: 'Pacient',
    reload: true,
    run: async () => {
      await saveIntroSeen();
      await saveRole('patient');
    },
  },
  {
    section: 'Pohled',
    title: 'Volba pohledu',
    description: 'Obrazovka „Kdo aplikaci používá?“',
    reload: true,
    run: () => saveRole(null),
  },
  {
    section: 'Pohled',
    title: 'Úvodní průvodce',
    description: 'Ukáže intro jako při prvním spuštění (bez mazání náramku)',
    reload: true,
    run: async () => {
      await saveRole(null);
      await AsyncStorage.removeItem(`${APP_PREFIX}intro`);
    },
  },
  {
    section: 'Pohled',
    title: 'Návod k focení',
    description: 'Ukáže návod „Jak vyfotit tác“ znovu u příští fotky před jídlem',
    run: async () => {
      await AsyncStorage.removeItem(`${APP_PREFIX}photoGuide`);
      return 'Hotovo: návod se ukáže u příští fotky před jídlem.';
    },
  },
  {
    section: 'Aplikace',
    title: 'Restart appky',
    description: 'Načte znovu uložená data a obrazovky, bez vypnutí appky',
    reload: true,
    run: () => undefined,
  },
  {
    section: 'Aplikace',
    title: 'Info',
    run: async () => {
      const raw = await AsyncStorage.getItem(`${APP_PREFIX}patient`);
      const code = raw ? (JSON.parse(raw) as { code?: string }).code : undefined;
      return [
        `API: ${API_URL}`,
        `Verze: ${Constants.expoConfig?.version ?? '?'}`,
        `Dev server: ${Constants.expoConfig?.hostUri ?? '–'}`,
        `Náramek: ${code ? shortCode(code) : '–'}`,
      ].join('\n');
    },
  },
];
