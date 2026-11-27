import { useState } from 'react';
import { ActivityIndicator, Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { uploadPlatePhoto, waitForTray, type Patient, type TrayMatch } from './api';
import { capturePlatePhoto } from './photo';

type Props = { patient: Patient; onDone: () => void };

type Status =
  | { kind: 'idle' }
  | { kind: 'busy'; message: string }
  | { kind: 'done'; message: string }
  | { kind: 'error'; message: string };

export function PatientScreen({ patient, onDone }: Props) {
  const [status, setStatus] = useState<Status>({ kind: 'idle' });
  const [previewUri, setPreviewUri] = useState<string | null>(null);
  const [tray, setTray] = useState<TrayMatch | null>(null);

  async function takeTrayPhoto() {
    try {
      const photo = await capturePlatePhoto();
      if (!photo) return;
      setPreviewUri(photo.previewUri);
      setTray(null);

      setStatus({ kind: 'busy', message: 'Uploading…' });
      const stored = await uploadPlatePhoto(patient.patient_id, photo);
      // Shows up in the terminal running `make mobile`.
      console.log('Plate photo stored in IRIS:', stored.document_reference_id);

      setStatus({ kind: 'busy', message: 'Reading the tray tag…' });
      const result = await waitForTray(stored.document_reference_id, (s) => {
        if (s.status === 'requested')
          setStatus({ kind: 'busy', message: 'Reading the tray tag… (first photo can take a minute)' });
      });
      if (result.status === 'failed' || !result.result) {
        throw new Error(`Tag reading failed: ${result.error ?? 'unknown error'}`);
      }
      setTray(result.result);
      setStatus(
        result.result.ok
          ? { kind: 'done', message: 'Tray matched to the menu' }
          : { kind: 'error', message: 'Needs manual confirmation' },
      );
    } catch (e) {
      const message = e instanceof Error ? e.message : String(e);
      console.error('Plate photo upload failed:', message);
      setStatus({ kind: 'error', message });
    }
  }

  const busy = status.kind === 'busy';

  return (
    <View style={styles.container}>
      <View style={styles.profile}>
        <Silhouette />
        <Text style={styles.label}>Patient</Text>
        <Text style={styles.code} selectable>
          {patient.code}
        </Text>
        <Text style={styles.meta}>Patient/{patient.patient_id}</Text>
      </View>

      {previewUri && <Image source={{ uri: previewUri }} style={styles.preview} />}

      {tray && <TrayResult tray={tray} />}

      <Pressable
        onPress={takeTrayPhoto}
        disabled={busy}
        style={({ pressed }) => [styles.button, (pressed || busy) && styles.dimmed]}
      >
        <Text style={styles.buttonText}>Take tray photo</Text>
      </Pressable>

      <View style={styles.statusRow}>
        {busy && <ActivityIndicator />}
        {status.kind !== 'idle' && (
          <Text style={[styles.status, status.kind === 'error' && styles.error]}>{status.message}</Text>
        )}
      </View>

      <Pressable onPress={onDone} disabled={busy} style={({ pressed }) => pressed && styles.dimmed}>
        <Text style={styles.link}>Scan another wristband</Text>
      </Pressable>
    </View>
  );
}

const MEALS: Record<string, string> = { Sn: 'Breakfast', Ob: 'Lunch', Ve: 'Dinner' };

function TrayResult({ tray }: { tray: TrayMatch }) {
  const { tag, totals } = tray;
  return (
    <ScrollView style={styles.result} contentContainerStyle={{ gap: 4 }}>
      <Text style={styles.resultTitle}>
        Diet {tag.diet ?? '?'} · {MEALS[tag.meal ?? ''] ?? tag.meal ?? '?'} · {tag.date ?? '?'}
      </Text>
      {tray.recipes.map((r) => (
        <Text key={`${r.meal}-${r.name}`} style={styles.resultLine}>
          • {r.name} ({Math.round(r.energy_kj)} kJ)
        </Text>
      ))}
      {tray.recipes.length > 0 && (
        <Text style={styles.resultTotals}>
          {Math.round(totals.energy_kj ?? 0)} kJ · protein {totals.protein_g ?? 0} g · carbs {totals.carbs_g ?? 0} g ·
          fat {totals.fat_g ?? 0} g
        </Text>
      )}
      {tray.warnings.map((w) => (
        <Text key={w} style={styles.warning}>
          ⚠ {w}
        </Text>
      ))}
    </ScrollView>
  );
}

// Generic person placeholder: the app deliberately has no real patient photo or name.
function Silhouette() {
  return (
    <View style={silhouette.frame}>
      <View style={silhouette.head} />
      <View style={silhouette.body} />
    </View>
  );
}

const silhouette = StyleSheet.create({
  frame: {
    width: 120,
    height: 120,
    borderRadius: 60,
    backgroundColor: '#dfe3e8',
    alignItems: 'center',
    justifyContent: 'flex-end',
    overflow: 'hidden',
  },
  head: { width: 44, height: 44, borderRadius: 22, backgroundColor: '#9aa4b1', marginBottom: 6 },
  body: { width: 84, height: 44, borderTopLeftRadius: 42, borderTopRightRadius: 42, backgroundColor: '#9aa4b1' },
});

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#fff', alignItems: 'center', justifyContent: 'center', gap: 16, padding: 24 },
  profile: { alignItems: 'center', gap: 6 },
  label: { marginTop: 8, color: '#666', fontSize: 14, textTransform: 'uppercase', letterSpacing: 1 },
  code: { fontSize: 18, fontWeight: '600', fontVariant: ['tabular-nums'], textAlign: 'center' },
  meta: { color: '#888', fontSize: 13 },
  preview: { width: '100%', aspectRatio: 4 / 3, borderRadius: 12, backgroundColor: '#f2f2f2' },
  button: { backgroundColor: '#1f6feb', paddingVertical: 14, paddingHorizontal: 32, borderRadius: 999 },
  dimmed: { opacity: 0.6 },
  buttonText: { color: '#fff', fontSize: 17, fontWeight: '600' },
  statusRow: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 40 },
  status: { textAlign: 'center', color: '#333' },
  error: { color: '#c62828' },
  link: { color: '#1f6feb', fontSize: 16 },
  result: { alignSelf: 'stretch', maxHeight: 220, backgroundColor: '#f6f8fa', borderRadius: 12, padding: 12 },
  resultTitle: { fontSize: 16, fontWeight: '600', marginBottom: 4 },
  resultLine: { fontSize: 14, color: '#333' },
  resultTotals: { fontSize: 13, color: '#555', marginTop: 6 },
  warning: { fontSize: 13, color: '#b26a00' },
});
