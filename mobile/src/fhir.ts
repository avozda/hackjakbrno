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

export type DocumentReference = {
  resourceType: 'DocumentReference';
  id?: string;
  status: 'current';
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

// POST a resource and return it as stored (falls back to reading the Location header).
async function create<T extends { id?: string }>(resource: object): Promise<T> {
  const type = (resource as { resourceType: string }).resourceType;
  const res = await fetch(`${FHIR_BASE_URL}/${type}`, {
    method: 'POST',
    headers: headers(),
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

export async function uploadPlatePhoto(photo: PlatePhoto): Promise<DocumentReference> {
  if (!FHIR_BASE_URL) {
    throw new Error('EXPO_PUBLIC_FHIR_BASE_URL is not set (see mobile/.env.example)');
  }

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
