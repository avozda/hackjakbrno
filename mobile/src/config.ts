// Settings come from mobile/.env.local (git-ignored; copy mobile/.env.example).
// EXPO_PUBLIC_* values are inlined into the JS bundle: never put credentials here.
// The app only talks to our api service; IRIS credentials live on the server.

// Default: the deployed api on Railway, also in dev. Set EXPO_PUBLIC_API_URL to use a local
// `make api` instead.
const DEPLOYED_API_URL = 'https://api-production-7a0605e8.up.railway.app';

export const API_URL = (process.env.EXPO_PUBLIC_API_URL || DEPLOYED_API_URL).replace(/\/+$/, '');
