import { FHIR_BASE_URL, FHIR_PASSWORD, FHIR_USERNAME } from './config';

// IRIS for Health is the blob store: the image goes in as a FHIR Binary, then a
// DocumentReference carries the metadata and points at it ("Binary/<id>").
// Two requests rather than one transaction Bundle, because IRIS does not rewrite
// urn:uuid placeholders inside Attachment.url.

export type PlatePhoto = {
  base64: string; // image bytes, Base64 (no data: prefix)
  contentType: string; // e.g. image/jpeg
  width: number;
  height: number;
};

// Identifier system for the code printed on the patient's wristband QR.
export const WRISTBAND_SYSTEM = 'urn:stoptusinapp:wristband';

export type Patient = {
  resourceType: 'Patient';
  id: string;
  identifier: { system: string; value: string }[];
  meta?: { versionId?: string; lastUpdated?: string };
};

export type DocumentReference = {
  resourceType: 'DocumentReference';
  id?: string;
  status: 'current';
  subject: { reference: string };
  type: { text: string };
  description: string;
  date: string;
  content: {
    attachment: {
      contentType: string;
      url: string;
      size: number;
      title: string;
      creation: string;
    };
  }[];
  meta?: { versionId?: string; lastUpdated?: string };
};

function headers(): Record<string, string> {
  return {
    'Content-Type': 'application/fhir+json',
    Accept: 'application/fhir+json',
    Prefer: 'return=representation',
    Authorization: `Basic ${btoa(`${FHIR_USERNAME}:${FHIR_PASSWORD}`)}`,
  };
}

function requireBaseUrl() {
  if (!FHIR_BASE_URL) {
    throw new Error('EXPO_PUBLIC_FHIR_BASE_URL is not set (see mobile/.env.example)');
  }
}

// POST a resource and return it as stored (falls back to reading the Location header).
// `ifNoneExist` makes it a FHIR conditional create: an existing match is returned instead.
async function create<T extends { id?: string }>(resource: object, ifNoneExist?: string): Promise<T> {
  const type = (resource as { resourceType: string }).resourceType;
  const res = await fetch(`${FHIR_BASE_URL}/${type}`, {
    method: 'POST',
    headers: ifNoneExist ? { ...headers(), 'If-None-Exist': ifNoneExist } : headers(),
    body: JSON.stringify(resource),
  });
  const text = await res.text();
  if (!res.ok) {
    throw new Error(`POST ${type} failed: HTTP ${res.status} ${text.slice(0, 300)}`);
  }
  if (text) return JSON.parse(text) as T;
  const id = res.headers.get('location')?.match(new RegExp(`${type}/([^/]+)`))?.[1];
  if (!id) throw new Error(`POST ${type}: no body and no Location header`);
  return { ...(resource as T), id };
}

function base64ByteLength(b64: string): number {
  const padding = b64.endsWith('==') ? 2 : b64.endsWith('=') ? 1 : 0;
  return Math.floor((b64.length * 3) / 4) - padding;
}

// Wristband codes are random hex from the wristband page; reject anything else
// (URLs, product barcodes) before it reaches a FHIR search.
const WRISTBAND_CODE = /^[A-Za-z0-9._-]{4,128}$/;

export function isWristbandCode(value: string): boolean {
  return WRISTBAND_CODE.test(value);
}

// Find the Patient for a wristband code, creating it on first scan.
export async function getOrCreatePatient(code: string): Promise<Patient> {
  requireBaseUrl();
  if (!isWristbandCode(code)) throw new Error(`Not a wristband code: ${code.slice(0, 60)}`);
  return create<Patient>(
    { resourceType: 'Patient', identifier: [{ system: WRISTBAND_SYSTEM, value: code }] },
    `identifier=${encodeURIComponent(`${WRISTBAND_SYSTEM}|${code}`)}`,
  );
}

export async function uploadPlatePhoto(photo: PlatePhoto, patientId: string): Promise<DocumentReference> {
  requireBaseUrl();

  // 1. Blob
  const binary = await create<{ id?: string }>({
    resourceType: 'Binary',
    contentType: photo.contentType,
    data: photo.base64,
  });

  // 2. Metadata
  const now = new Date().toISOString();
  const extension = photo.contentType.split('/')[1] ?? 'bin';
  return create<DocumentReference>({
    resourceType: 'DocumentReference',
    status: 'current',
    subject: { reference: `Patient/${patientId}` },
    type: { text: 'Plate photo' },
    description: `Plate photo ${photo.width}x${photo.height}`,
    date: now,
    content: [
      {
        attachment: {
          contentType: photo.contentType,
          url: `Binary/${binary.id}`,
          size: base64ByteLength(photo.base64),
          title: `plate-${now}.${extension}`,
          creation: now,
        },
      },
    ],
  });
}
