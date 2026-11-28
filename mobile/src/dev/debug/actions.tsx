import AsyncStorage from '@react-native-async-storage/async-storage';
import { scanFromURLAsync } from 'expo-camera';
import Constants from 'expo-constants';
import * as ImagePicker from 'expo-image-picker';
import type { ReactNode } from 'react';
import { DevSettings } from 'react-native';

import { isWristbandCode, resolvePatient } from '../../api';
import { API_URL } from '../../config';
import { loadPairedPatient, saveIntroSeen, savePairedPatient, saveRole, shortCode, type Role } from '../../storage';
import { debugHooks } from './hooks';
import { PatientQr } from './PatientQr';

// Debug menu entries. To add one, append an object to DEBUG_ACTIONS; sections show in first-seen order.
// `run` may return text or a component: it is shown under the list. `reload` restarts the JS app
// afterwards so every screen re-reads storage. `confirm` asks before running. `when` limits the
// entry to one view (the role saved on the phone).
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

function randomCode(): string {
  return Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join('');
}

export const DEBUG_ACTIONS: DebugAction[] = [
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
    section: 'Aplikace',
    title: 'Restart appky',
    run: () => DevSettings.reload(),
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
