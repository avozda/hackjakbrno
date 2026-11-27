import { useState } from 'react';
import { ActivityIndicator, Image, Pressable, StyleSheet, Text, View } from 'react-native';

import { uploadPlatePhoto, WRISTBAND_SYSTEM, type Patient } from './fhir';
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
  const code = patient.identifier.find((i) => i.system === WRISTBAND_SYSTEM)?.value ?? '—';

  async function takeTrayPhoto() {
    try {
      const photo = await capturePlatePhoto();
      if (!photo) return;
      setPreviewUri(photo.previewUri);

      setStatus({ kind: 'busy', message: 'Uploading to IRIS…' });
      const documentReference = await uploadPlatePhoto(photo, patient.id);

      // Shows up in the terminal running `make mobile`.
      console.log('Plate photo stored in IRIS:', JSON.stringify(documentReference, null, 2));
      const attachment = documentReference.content[0].attachment;
      setStatus({
        kind: 'done',
        message: `Saved ${attachment.url} (${Math.round(attachment.size / 1024)} KB)\nDocumentReference/${documentReference.id}`,
      });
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
          {code}
        </Text>
        <Text style={styles.meta}>Patient/{patient.id}</Text>
      </View>

      {previewUri && <Image source={{ uri: previewUri }} style={styles.preview} />}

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
});
