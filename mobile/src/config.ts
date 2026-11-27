// Settings come from mobile/.env.local (git-ignored; copy mobile/.env.example).
// EXPO_PUBLIC_* values are inlined into the JS bundle: never put credentials here.
// The app only talks to our api service; IRIS credentials live on the server.

export const API_URL = (process.env.EXPO_PUBLIC_API_URL ?? '').replace(/\/+$/, '');
