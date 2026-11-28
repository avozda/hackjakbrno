import { useEffect, useState } from 'react';
import { ActivityIndicator, Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import {
  confirmLeftovers,
  getIntake,
  getOpenTray,
  photoImageUrl,
  uploadAfterPhoto,
  uploadPlatePhoto,
  waitForLeftovers,
  waitForTray,
  type IntakeSummary,
  type LeftoverResult,
  type Patient,
  type TrayMatch,
} from './api';
import { LeftoversCard } from './Leftovers';
import { capturePlatePhoto } from './photo';

// A served tray whose after-meal photo is still missing.
type OpenTray = { beforeId: string; tray: TrayMatch };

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
  const [openTray, setOpenTray] = useState<OpenTray | null>(null);
  const [leftovers, setLeftovers] = useState<{ afterId: string; result: LeftoverResult; recipes: TrayMatch['recipes'] } | null>(null);
  const [intake, setIntake] = useState<IntakeSummary | null>(null);

  // After a fresh wristband scan: is there a served tray waiting for its after photo?
  useEffect(() => {
    getOpenTray(patient.patient_id)
      .then((o) => {
        if (o.before_document_reference_id && o.tray?.result)
          setOpenTray({ beforeId: o.before_document_reference_id, tray: o.tray.result });
      })
      .catch((e) => console.warn('open tray lookup failed', e));
    getIntake(patient.patient_id)
      .then(setIntake)
      .catch((e) => console.warn('intake lookup failed', e));
  }, [patient.patient_id]);

  function refreshIntake() {
    getIntake(patient.patient_id)
      .then(setIntake)
      .catch((e) => console.warn('intake lookup failed', e));
  }

  async function takeAfterPhoto() {
    if (!openTray) return;
    try {
      const photo = await capturePlatePhoto();
      if (!photo) return;
      setPreviewUri(photo.previewUri);
      setTray(null);
      setStatus({ kind: 'busy', message: 'Uploading after photo…' });
      const stored = await uploadAfterPhoto(openTray.beforeId, photo);
      setStatus({ kind: 'busy', message: 'Estimating what was eaten…' });
      const result = await waitForLeftovers(stored.document_reference_id);
      if (result.status === 'failed' || !result.result) {
        throw new Error(`Leftover estimate failed: ${result.error ?? 'unknown error'}`);
      }
      setLeftovers({ afterId: stored.document_reference_id, result: result.result, recipes: openTray.tray.recipes });
      setOpenTray(null);
      setStatus(
        result.result.needs_confirmation
          ? { kind: 'error', message: 'Please check the highlighted items' }
          : { kind: 'done', message: 'Estimated — confirm or correct' },
      );
      refreshIntake();
    } catch (e) {
      const message = e instanceof Error ? e.message : String(e);
      console.error('After photo failed:', message);
      setStatus({ kind: 'error', message });
    }
  }

  async function confirm(fractionsLeft: number[]) {
    if (!leftovers) return;
    try {
      setStatus({ kind: 'busy', message: 'Saving…' });
      const saved = await confirmLeftovers(leftovers.afterId, fractionsLeft);
      if (saved.result) setLeftovers({ ...leftovers, result: saved.result });
      setStatus({ kind: 'done', message: 'Saved to the patient record' });
      refreshIntake();
    } catch (e) {
      setStatus({ kind: 'error', message: e instanceof Error ? e.message : String(e) });
    }
  }

  async function takeTrayPhoto() {
    try {
      const photo = await capturePlatePhoto();
      if (!photo) return;
      setPreviewUri(photo.previewUri);
      setTray(null);
      setLeftovers(null);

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
      if (result.result.ok) setOpenTray({ beforeId: stored.document_reference_id, tray: result.result });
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
    <ScrollView style={styles.screen} contentContainerStyle={styles.container}>
      <View style={styles.profile}>
        <Silhouette />
        <Text style={styles.label}>Patient</Text>
        <Text style={styles.code} selectable>
          {patient.code}
        </Text>
        <Text style={styles.meta}>Patient/{patient.patient_id}</Text>
      </View>

      {previewUri && <Image source={{ uri: previewUri }} style={styles.preview} />}

      {intake && intake.recent_meals.length > 0 && <IntakeLine intake={intake} />}

      {tray && <TrayResult tray={tray} />}

      {leftovers && (
        <LeftoversCard
          key={leftovers.afterId + String(leftovers.result.confirmed)}
          result={leftovers.result}
          recipes={leftovers.recipes}
          busy={busy}
          onConfirm={confirm}
        />
      )}

      {openTray && !busy && (
        <View style={styles.guide}>
          <Image source={{ uri: photoImageUrl(openTray.beforeId) }} style={styles.guideImage} />
          <Text style={styles.guideText}>
            Served: {MEALS[openTray.tray.tag.meal ?? ''] ?? openTray.tray.tag.meal} {openTray.tray.tag.date}.{'\n'}
            Take the after photo from the same angle.
          </Text>
        </View>
      )}

      {openTray && (
        <Pressable
          onPress={takeAfterPhoto}
          disabled={busy}
          style={({ pressed }) => [styles.button, styles.afterButton, (pressed || busy) && styles.dimmed]}
        >
          <Text style={styles.buttonText}>Photo after the meal</Text>
        </Pressable>
      )}

      <Pressable
        onPress={takeTrayPhoto}
        disabled={busy}
        style={({ pressed }) => [openTray ? styles.secondary : styles.button, (pressed || busy) && styles.dimmed]}
      >
        <Text style={openTray ? styles.secondaryText : styles.buttonText}>
          {openTray ? 'New tray (before the meal)' : 'Take tray photo'}
        </Text>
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
    </ScrollView>
  );
}

function IntakeLine({ intake }: { intake: IntakeSummary }) {
  const meals = intake.recent_meals
    .map((m) => (m.energy_percent == null ? '?' : `${Math.round(m.energy_percent)}%`))
    .join(' · ');
  return (
    <View style={[styles.intake, intake.low_intake && styles.intakeLow]}>
      <Text style={styles.intakeText}>Last meals (energy eaten): {meals}</Text>
      {intake.low_intake && <Text style={styles.intakeAlert}>⚠ Low intake — notify nurse / nutrition therapist</Text>}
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
  screen: { flex: 1, backgroundColor: '#fff' },
  container: { flexGrow: 1, alignItems: 'center', justifyContent: 'center', gap: 16, padding: 24, paddingTop: 56 },
  afterButton: { backgroundColor: '#1a7f37' },
  secondary: { paddingVertical: 10, paddingHorizontal: 24, borderRadius: 999, borderWidth: 1, borderColor: '#1f6feb' },
  secondaryText: { color: '#1f6feb', fontSize: 15, fontWeight: '600' },
  guide: { alignSelf: 'stretch', flexDirection: 'row', gap: 12, alignItems: 'center' },
  guideImage: { width: 96, height: 128, borderRadius: 8, backgroundColor: '#f2f2f2' },
  guideText: { flex: 1, color: '#444', fontSize: 14 },
  intake: { alignSelf: 'stretch', borderRadius: 10, padding: 10, backgroundColor: '#f6f8fa' },
  intakeLow: { backgroundColor: '#ffebe9' },
  intakeText: { fontSize: 13, color: '#333' },
  intakeAlert: { fontSize: 14, color: '#c62828', fontWeight: '600', marginTop: 2 },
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
