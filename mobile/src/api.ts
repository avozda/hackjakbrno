import { File } from 'expo-file-system';

import { API_URL } from './config';

// Client for the api service (app/api/main.py). The server resolves wristbands to FHIR
// Patients, stores photos in IRIS and reads each photo's tray tag in the background.

export type Patient = { patient_id: string; code: string };

export type Recipe = {
  meal: string;
  name: string;
  energy_kj: number;
  protein_g: number;
  carbs_g: number;
  fat_g: number;
};

export type TrayMatch = {
  ok: boolean;
  needs_confirmation: boolean;
  tag: { diet: number | null; meal: string | null; date: string | null; seconds: number };
  recipes: Recipe[];
  totals: Partial<Record<'energy_kj' | 'protein_g' | 'carbs_g' | 'fat_g', number>>;
  fhir: { patient: string | null; nutrition_order: string | null };
  warnings: string[];
};

// FHIR Task.status of the background tag reading.
export type TrayStatus = {
  status: 'requested' | 'in-progress' | 'completed' | 'failed';
  task_id: string | null;
  updated_at: string | null;
  result: TrayMatch | null;
  error: string | null;
};

export type StoredPhoto = {
  patient_id: string;
  document_reference_id: string;
  binary_id: string;
  content_type: string;
  size: number;
  created_at: string;
  tray: TrayStatus;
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

export async function getTrayStatus(documentReferenceId: string): Promise<TrayStatus> {
  const res = await fetch(url(`/v1/photos/${encodeURIComponent(documentReferenceId)}/tray`), {
    headers: { Accept: 'application/json' },
  });
  return parse<TrayStatus>(res, 'Tray status');
}

// Polls until the tag has been read (or failed). The first photo after a quiet period can take
// a minute or more while the model on Modal starts up.
export async function waitForTray(
  documentReferenceId: string,
  onUpdate?: (status: TrayStatus) => void,
  { intervalMs = 2000, timeoutMs = 4 * 60 * 1000 } = {},
): Promise<TrayStatus> {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    const status = await getTrayStatus(documentReferenceId);
    onUpdate?.(status);
    if (status.status === 'completed' || status.status === 'failed') return status;
    if (Date.now() > deadline) throw new Error('Tag reading is taking too long, try again later');
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
}

// --- After-meal photo -> leftovers (app/api/leftovers.py) ------------------------------------

export type LeftoverItem = {
  index: number;
  name: string;
  meal: string | null;
  kind: 'soup' | 'countable' | 'bread' | 'loose';
  portion?: { amount: number; unit: 'g' | 'ml' } | null; // normal served portion; absent on older results
  fraction_left: number; // 0 = all eaten, 1 = untouched
  confidence: 'high' | 'medium' | 'low' | 'confirmed';
  note: string;
  energy_kj: number; // eaten amounts
  protein_g: number;
  carbs_g: number;
  fat_g: number;
};

type Nutrients = { energy_kj: number; energy_kcal: number; protein_g: number; carbs_g: number; fat_g: number };

export type LeftoverResult = {
  items: LeftoverItem[];
  intake: { eaten: Nutrients; served: Nutrients; percent_eaten: { energy: number | null; protein: number | null } };
  needs_confirmation: boolean;
  confirmed?: boolean;
  warnings: string[];
  model: string;
  fhir?: { observation: string };
};

export type LeftoverStatus = {
  status: 'requested' | 'in-progress' | 'completed' | 'failed';
  task_id: string | null;
  updated_at: string | null;
  result: LeftoverResult | null;
  error: string | null;
};

export type OpenTray = { before_document_reference_id: string | null; tray: TrayStatus | null };

export type AfterPhoto = {
  patient_id: string;
  before_document_reference_id: string;
  document_reference_id: string;
  leftovers: LeftoverStatus;
};

export type MenuOptions = {
  dates: string[];
  diets: number[];
  meals: string[];
};

export type DailyTarget = {
  date: string;
  diet: number;
  energy_kj: number;
  protein_g: number;
  carbs_g: number;
  fat_g: number;
  energy_kcal: number;
};

export type IntakeMeal = {
  at: string;
  energy_percent: number | null;
  protein_percent: number | null;
  carbs_g?: number | null;
  status: string; // 'preliminary' = model estimate, 'final' | 'amended' = confirmed by a nurse
  before_document_reference_id?: string | null;
  after_document_reference_id?: string | null;
  meal?: string | null; // Sn / Ob / Ve …
};

export type IntakeDay = {
  date: string;
  meals: number;
  energy_kj: number;
  protein_g: number;
  carbs_g?: number;
  fat_g?: number;
};

export type IntakeSummary = {
  days: IntakeDay[];
  recent_meals: IntakeMeal[]; // last 3, newest first (the low-intake rule)
  meals?: IntakeMeal[]; // history, newest first (newer servers)
  low_intake: boolean;
  rule: string;
  diet?: number | null;
  daily_target?: DailyTarget | null;
};

export type WardPatient = {
  patient_id: string | null;
  code?: string | null; // wristband code; missing on older servers
  meals: number;
  avg_energy_percent: number | null;
  low_meals: number;
  last_meal_at: string | null;
  low_intake_flag: boolean;
  unconfirmed_meals?: number;
};

export type WardOverview = {
  source: string;
  patients_tracked: number;
  patients_flagged: number;
  unconfirmed_total?: number;
  patients: WardPatient[];
};

export type KitchenWasteDish = {
  dish: string;
  meals_observed: number;
  avg_percent_left: number | null;
  avg_percent_eaten: number | null;
  served_protein_g: number | null;
  served_energy_kj: number | null;
  category: string | null;
};

export type KitchenWasteResponse = {
  source: string;
  dishes: KitchenWasteDish[];
};

export type AlertEvent = {
  id: number;
  patient_id: string;
  code?: string | null;
  observation_id: string | null;
  flag_id: string | null;
  active: boolean;
  low_meals: number | null;
  evaluated_meals: number | null;
  latest_energy_percent: number | null;
  rule: string | null;
  event_time_utc: string | null;
};

export type AlertHistoryResponse = {
  source: string;
  alerts: AlertEvent[];
};

export function photoImageUrl(documentReferenceId: string): string {
  return url(`/v1/photos/${encodeURIComponent(documentReferenceId)}/image`);
}

export async function getOpenTray(patientId: string): Promise<OpenTray> {
  const res = await fetch(url(`/v1/patients/${encodeURIComponent(patientId)}/open-tray`), {
    headers: { Accept: 'application/json' },
  });
  return parse<OpenTray>(res, 'Open tray lookup');
}

export async function uploadAfterPhoto(beforeDocumentReferenceId: string, photo: PhotoFile): Promise<AfterPhoto> {
  const form = new FormData();
  form.append('file', new File(photo.uri));
  const res = await fetch(url(`/v1/photos/${encodeURIComponent(beforeDocumentReferenceId)}/after`), {
    method: 'POST',
    headers: { Accept: 'application/json' },
    body: form,
  });
  return parse<AfterPhoto>(res, 'After photo upload');
}

export async function getLeftovers(afterDocumentReferenceId: string): Promise<LeftoverStatus> {
  const res = await fetch(url(`/v1/photos/${encodeURIComponent(afterDocumentReferenceId)}/leftovers`), {
    headers: { Accept: 'application/json' },
  });
  return parse<LeftoverStatus>(res, 'Leftovers status');
}

export async function waitForLeftovers(
  afterDocumentReferenceId: string,
  { intervalMs = 2000, timeoutMs = 4 * 60 * 1000 } = {},
): Promise<LeftoverStatus> {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    const status = await getLeftovers(afterDocumentReferenceId);
    if (status.status === 'completed' || status.status === 'failed') return status;
    if (Date.now() > deadline) throw new Error('Leftover estimate is taking too long, try again later');
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
}

export async function confirmLeftovers(afterDocumentReferenceId: string, fractionsLeft: number[]): Promise<LeftoverStatus> {
  const res = await fetch(url(`/v1/photos/${encodeURIComponent(afterDocumentReferenceId)}/leftovers`), {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({ fractions_left: fractionsLeft }),
  });
  return parse<LeftoverStatus>(res, 'Confirm leftovers');
}

export async function getIntake(patientId: string): Promise<IntakeSummary> {
  const res = await fetch(url(`/v1/patients/${encodeURIComponent(patientId)}/intake`), {
    headers: { Accept: 'application/json' },
  });
  return parse<IntakeSummary>(res, 'Intake summary');
}

export async function getMenuOptions(): Promise<MenuOptions> {
  const res = await fetch(url('/v1/menu/options'), {
    headers: { Accept: 'application/json' },
  });
  return parse<MenuOptions>(res, 'Menu options');
}

export async function overrideTray(
  documentReferenceId: string,
  selection: { date: string; diet: number; meal: string },
): Promise<TrayStatus> {
  const res = await fetch(url(`/v1/photos/${encodeURIComponent(documentReferenceId)}/tray`), {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(selection),
  });
  return parse<TrayStatus>(res, 'Manual tray selection');
}

export async function getWardAnalytics(): Promise<WardOverview> {
  const res = await fetch(url('/v1/analytics/ward'), {
    headers: { Accept: 'application/json' },
  });
  return parse<WardOverview>(res, 'Ward analytics');
}

export async function getKitchenWaste(limit = 30): Promise<KitchenWasteResponse> {
  const res = await fetch(url(`/v1/analytics/kitchen-waste?limit=${encodeURIComponent(String(limit))}`), {
    headers: { Accept: 'application/json' },
  });
  return parse<KitchenWasteResponse>(res, 'Kitchen waste analytics');
}

export async function getAlertHistory(limit = 20): Promise<AlertHistoryResponse> {
  const res = await fetch(url(`/v1/analytics/alerts?limit=${encodeURIComponent(String(limit))}`), {
    headers: { Accept: 'application/json' },
  });
  return parse<AlertHistoryResponse>(res, 'Alert history');
}
