import { File } from 'expo-file-system';

import { parse, url, type PhotoFile, type StoredPhoto } from '../api';

// QUARANTINE (ward-beta): client for /v1/ward/* (app/api/ward.py). Delete src/ward/ to remove it.

export const WARD = 'INT2';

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

export type Occupant = { patient_id: string; code: string | null; tray: BedTray };

export type Bed = {
  bed_code: string;
  location_id: string;
  label: string;
  short: string; // "12A"
  encounter_id: string | null;
  occupant: Occupant | null;
};

export type Board = { ward: string; name: string; rooms: { code: string; name: string; beds: Bed[] }[] };

export type BedAddress = { bed_code: string | null; label: string | null; short?: string };

const JSON_HEADERS = { 'Content-Type': 'application/json', Accept: 'application/json' };

// null = the ward does not exist yet (create the demo one).
export async function getBoard(ward = WARD): Promise<Board | null> {
  const res = await fetch(url(`/v1/ward/wards/${encodeURIComponent(ward)}/board`), { headers: { Accept: 'application/json' } });
  if (res.status === 404) return null;
  return parse<Board>(res, 'Ward board');
}

export async function createDemoWard(): Promise<void> {
  await parse(await fetch(url('/v1/ward/demo'), { method: 'POST', headers: JSON_HEADERS }), 'Demo ward');
}

export async function assignBed(bedCode: string, patientId: string): Promise<void> {
  const res = await fetch(url(`/v1/ward/beds/${encodeURIComponent(bedCode)}/patient`), {
    method: 'PUT',
    headers: JSON_HEADERS,
    body: JSON.stringify({ patient_id: patientId }),
  });
  await parse(res, 'Bed assignment');
}

export async function freeBed(bedCode: string): Promise<void> {
  await parse(await fetch(url(`/v1/ward/beds/${encodeURIComponent(bedCode)}/patient`), { method: 'DELETE' }), 'Free bed');
}

// Before photo for whoever lies in the bed; the server puts the bed on the tray.
export async function uploadBedPhoto(bedCode: string, photo: PhotoFile): Promise<StoredPhoto & { address: BedAddress }> {
  const form = new FormData();
  form.append('file', new File(photo.uri));
  const res = await fetch(url(`/v1/ward/beds/${encodeURIComponent(bedCode)}/photos`), {
    method: 'POST',
    headers: { Accept: 'application/json' },
    body: form,
  });
  return parse(res, 'Photo upload');
}
