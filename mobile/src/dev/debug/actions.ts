import AsyncStorage from '@react-native-async-storage/async-storage';
import Constants from 'expo-constants';
import { DevSettings } from 'react-native';

import { resolvePatient } from '../../api';
import { API_URL } from '../../config';
import { saveIntroSeen, savePairedPatient, saveRole, shortCode } from '../../storage';

// Debug menu entries. To add one, append an object to DEBUG_ACTIONS; sections show in first-seen order.
// `run` may return a string: it is shown under the list (info, results). `reload` restarts the JS app
// afterwards so every screen re-reads storage. `confirm` asks before running.
export type DebugAction = {
  section: string;
  title: string;
  description?: string;
  confirm?: string;
  reload?: boolean;
  run: () => Promise<string | void> | string | void;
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
