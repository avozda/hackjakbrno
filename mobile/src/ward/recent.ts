import AsyncStorage from '@react-native-async-storage/async-storage';

import type { Patient } from '../api';

// QUARANTINE (ward-beta): the patients this phone's nurse has scanned, newest first.

const KEY = 'porce.ward.recent';
const MAX = 50;

export async function loadRecent(): Promise<Patient[]> {
  try {
    const parsed = JSON.parse((await AsyncStorage.getItem(KEY)) ?? '[]') as Patient[];
    return parsed.filter((p) => p.patient_id && p.code);
  } catch {
    return [];
  }
}

async function save(list: Patient[]): Promise<Patient[]> {
  await AsyncStorage.setItem(KEY, JSON.stringify(list.slice(0, MAX)));
  return list.slice(0, MAX);
}

export async function addRecent(patient: Patient): Promise<Patient[]> {
  const list = await loadRecent();
  return save([patient, ...list.filter((p) => p.patient_id !== patient.patient_id)]);
}

export async function removeRecent(patientId: string): Promise<Patient[]> {
  return save((await loadRecent()).filter((p) => p.patient_id !== patientId));
}
