import AsyncStorage from '@react-native-async-storage/async-storage';

import type { Patient } from './api';

// Kept on the phone: which view the app opens in, and (patient view) the paired wristband, so a
// patient scans their wristband once a week and every meal in between goes straight to the photos.
export type Role = 'nurse' | 'patient';

const ROLE_KEY = 'porce.role';
const PATIENT_KEY = 'porce.patient';
const INTRO_KEY = 'porce.intro';
const PHOTO_GUIDE_KEY = 'porce.photoGuide';
const NURSE_SCANNED_KEY = 'porce.nurseScanned';

export async function loadRole(): Promise<Role | null> {
  const value = await AsyncStorage.getItem(ROLE_KEY);
  return value === 'nurse' || value === 'patient' ? value : null;
}

export async function saveRole(role: Role | null): Promise<void> {
  if (role) await AsyncStorage.setItem(ROLE_KEY, role);
  else await AsyncStorage.removeItem(ROLE_KEY);
}

// The intro guide is shown once, before the very first role choice.
export async function loadIntroSeen(): Promise<boolean> {
  return (await AsyncStorage.getItem(INTRO_KEY)) === '1';
}

export async function saveIntroSeen(): Promise<void> {
  await AsyncStorage.setItem(INTRO_KEY, '1');
}

// How to photograph a tray: shown in the camera before the first photo on this phone.
export async function loadPhotoGuideSeen(): Promise<boolean> {
  return (await AsyncStorage.getItem(PHOTO_GUIDE_KEY)) === '1';
}

export async function savePhotoGuideSeen(): Promise<void> {
  await AsyncStorage.setItem(PHOTO_GUIDE_KEY, '1');
}

// Nurse view: the wristband note in the scan card stays until the first patient is scanned.
export async function loadNurseScanned(): Promise<boolean> {
  return (await AsyncStorage.getItem(NURSE_SCANNED_KEY)) === '1';
}

export async function saveNurseScanned(): Promise<void> {
  await AsyncStorage.setItem(NURSE_SCANNED_KEY, '1');
}

// Nurse view: the patients scanned on this phone, last opened first, so the nurse switches between
// them from a list instead of scanning the wristband again.
const RECENT_KEY = 'porce.nurseRecent';
const RECENT_MAX = 50;

export async function loadRecentPatients(): Promise<Patient[]> {
  try {
    const parsed = JSON.parse((await AsyncStorage.getItem(RECENT_KEY)) ?? '[]') as Patient[];
    return parsed.filter((p) => p.patient_id && p.code);
  } catch {
    return [];
  }
}

async function saveRecentPatients(list: Patient[]): Promise<Patient[]> {
  const kept = list.slice(0, RECENT_MAX);
  await AsyncStorage.setItem(RECENT_KEY, JSON.stringify(kept));
  return kept;
}

export async function addRecentPatient(patient: Patient): Promise<Patient[]> {
  const list = await loadRecentPatients();
  return saveRecentPatients([{ patient_id: patient.patient_id, code: patient.code }, ...list.filter((p) => p.patient_id !== patient.patient_id)]);
}

export async function removeRecentPatients(ids: string[]): Promise<Patient[]> {
  return saveRecentPatients((await loadRecentPatients()).filter((p) => !ids.includes(p.patient_id)));
}

// The pairing lasts a week (about one hospital stay); after that the patient scans again, so a
// phone that changes hands does not keep sending photos under the previous patient.
const PAIRING_DAYS = 7;

export async function loadPairedPatient(): Promise<Patient | null> {
  const value = await AsyncStorage.getItem(PATIENT_KEY);
  if (!value) return null;
  try {
    const parsed = JSON.parse(value) as Patient & { paired_at?: number };
    if (!parsed.patient_id || !parsed.code) return null;
    const patient = { patient_id: parsed.patient_id, code: parsed.code };
    if (!parsed.paired_at) {
      await savePairedPatient(patient); // saved before pairings had a date: the week starts now
      return patient;
    }
    if (Date.now() - parsed.paired_at > PAIRING_DAYS * 24 * 60 * 60 * 1000) {
      await savePairedPatient(null);
      return null;
    }
    return patient;
  } catch {
    return null;
  }
}

export async function savePairedPatient(patient: Patient | null): Promise<void> {
  if (patient) await AsyncStorage.setItem(PATIENT_KEY, JSON.stringify({ ...patient, paired_at: Date.now() }));
  else await AsyncStorage.removeItem(PATIENT_KEY);
}

// "…984e": how a patient is shown in the UI (the app never knows a name).
export const shortCode = (code: string) => `…${code.slice(-4)}`;
