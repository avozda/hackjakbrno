import { File } from 'expo-file-system';

import { API_URL } from './config';

// Client for the api service (app/api/main.py). The server resolves wristbands to FHIR
// Patients, stores photos in IRIS and queues them for inference.

export type Patient = { patient_id: string; code: string };

export type StoredPhoto = {
  patient_id: string;
  document_reference_id: string;
  binary_id: string;
  content_type: string;
  size: number;
  created_at: string;
};

export type PhotoFile = { uri: string }; // local JPEG/PNG file (file:// URI)

// Same rule as the server: wristband codes are random hex, reject other QR codes early.
const WRISTBAND_CODE = /^[A-Za-z0-9._-]{4,128}$/;

export function isWristbandCode(value: string): boolean {
  return WRISTBAND_CODE.test(value);
}

function url(path: string): string {
  if (!API_URL) throw new Error('EXPO_PUBLIC_API_URL is not set (see mobile/.env.example)');
  return `${API_URL}${path}`;
}

async function parse<T>(res: Response, what: string): Promise<T> {
  const text = await res.text();
  if (!res.ok) {
    let detail = text.slice(0, 300);
    try {
      detail = JSON.parse(text).detail ?? detail;
    } catch {}
    throw new Error(`${what} failed: HTTP ${res.status} ${detail}`);
  }
  return JSON.parse(text) as T;
}

export async function resolvePatient(code: string): Promise<Patient> {
  const res = await fetch(url('/v1/patients/resolve'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({ code }),
  });
  return parse<Patient>(res, 'Patient lookup');
}

export async function uploadPlatePhoto(patientId: string, photo: PhotoFile): Promise<StoredPhoto> {
  // SDK 58's global fetch (expo/fetch) only accepts Blob-like parts with bytes(), not React
  // Native's old { uri, name, type } objects. expo-file-system's File is one; its name and
  // MIME type (from the .jpg extension) become the part's filename and Content-Type.
  const form = new FormData();
  form.append('file', new File(photo.uri));
  const res = await fetch(url(`/v1/patients/${encodeURIComponent(patientId)}/photos`), {
    method: 'POST',
    headers: { Accept: 'application/json' },
    body: form,
  });
  return parse<StoredPhoto>(res, 'Photo upload');
}
