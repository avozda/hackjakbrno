import AsyncStorage from '@react-native-async-storage/async-storage';

import type { Patient } from './api';

// Kept on the phone: which view the app opens in, and (patient view) the paired wristband, so a
// patient scans their wristband once and every later meal goes straight to the photos.
export type Role = 'nurse' | 'patient';

const ROLE_KEY = 'porce.role';
const PATIENT_KEY = 'porce.patient';

export async function loadRole(): Promise<Role | null> {
  const value = await AsyncStorage.getItem(ROLE_KEY);
  return value === 'nurse' || value === 'patient' ? value : null;
}

export async function saveRole(role: Role | null): Promise<void> {
  if (role) await AsyncStorage.setItem(ROLE_KEY, role);
  else await AsyncStorage.removeItem(ROLE_KEY);
}

export async function loadPairedPatient(): Promise<Patient | null> {
  const value = await AsyncStorage.getItem(PATIENT_KEY);
  if (!value) return null;
  try {
    const parsed = JSON.parse(value) as Patient;
    return parsed.patient_id && parsed.code ? parsed : null;
  } catch {
    return null;
  }
}

export async function savePairedPatient(patient: Patient | null): Promise<void> {
  if (patient) await AsyncStorage.setItem(PATIENT_KEY, JSON.stringify(patient));
  else await AsyncStorage.removeItem(PATIENT_KEY);
}

// "…984e": how a patient is shown in the UI (the app never knows a name).
export const shortCode = (code: string) => `…${code.slice(-4)}`;
