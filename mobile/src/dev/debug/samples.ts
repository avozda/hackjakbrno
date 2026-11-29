import { Directory, File, Paths } from 'expo-file-system';

export const pick = <T,>(list: T[]): T => list[Math.floor(Math.random() * list.length)];

// A random before/after pair from the repo (served by the Metro dev server, metro.config.js),
// downloaded to the phone's cache so it can be uploaded like a camera photo.
export async function samplePair(base: string): Promise<{ name: string; before: File; after: File }> {
  const pairs = (await (await fetch(`${base}/__dev/samples`)).json()) as { before: string; after: string }[];
  if (!pairs.length) throw new Error('Dev server nemá žádné ukázkové fotky.');
  const pair = pick(pairs);
  const dir = new Directory(Paths.cache, 'debug-samples');
  dir.create({ idempotent: true, intermediates: true });
  const get = (kind: 'before' | 'after', name: string) =>
    File.downloadFileAsync(`${base}/__dev/sample/${kind}/${name}`, new File(dir, `${kind}-${name}`), { idempotent: true });
  return { name: pair.after.replace(/\.jpg$/, ''), before: await get('before', pair.before), after: await get('after', pair.after) };
}

