import { parse, url } from '../api';

// QUARANTINE (ward-beta): client for /v1/ward/* (app/api/ward.py). Delete src/ward/ to remove it.

export type BedTray = {
  state: 'none' | 'reading' | 'failed' | 'unmatched' | 'served' | 'estimating' | 'collected';
  before_document_reference_id?: string;
  after_document_reference_id?: string;
  meal?: string | null;
  date?: string | null;
  diet?: number | null;
  eaten_percent?: number;
  at?: string;
};

export type PatientState = {
  patient_id: string;
  code: string | null;
  found: boolean;
  low_intake: boolean;
  tray: BedTray;
};

// State of the nurse's recent patients in one call, in the order asked for.
export async function getPatients(ids: string[]): Promise<PatientState[]> {
  if (!ids.length) return [];
  const res = await fetch(url(`/v1/ward/patients?ids=${ids.map(encodeURIComponent).join(',')}`), {
    headers: { Accept: 'application/json' },
  });
  return (await parse<{ patients: PatientState[] }>(res, 'Patients')).patients;
}
