// Settings come from mobile/.env.local (git-ignored; copy mobile/.env.example).
// EXPO_PUBLIC_* values are inlined into the JS bundle, so only use local dev credentials here.

export const FHIR_BASE_URL = (process.env.EXPO_PUBLIC_FHIR_BASE_URL ?? '').replace(/\/+$/, '');
export const FHIR_USERNAME = process.env.EXPO_PUBLIC_FHIR_USERNAME ?? '';
export const FHIR_PASSWORD = process.env.EXPO_PUBLIC_FHIR_PASSWORD ?? '';
