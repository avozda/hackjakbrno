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
import { capturePlatePhoto, type PhotoSource } from './photo';
import { c } from './theme';
import { Banner, Btn, TaskBar } from './ui';

// A served tray whose after-meal photo is still missing.
type OpenTray = { beforeId: string; tray: TrayMatch };

// Where this patient's tray stands, reported to the Aktivní podnosy list.
export type TrayStage = 'new' | 'waiting' | 'ready' | 'done';

type Props = { patient: Patient; onDone: () => void; onStage?: (stage: TrayStage, meal: string | null) => void };

type Status =
  | { kind: 'idle' }
  | { kind: 'busy'; message: string }
  | { kind: 'done'; message: string }
  | { kind: 'error'; message: string };

export const MEALS: Record<string, string> = { Sn: 'Snídaně', Př: 'Přesnídávka', Ob: 'Oběd', Sv: 'Svačina', Ve: 'Večeře', V2: '2. večeře' };

export function PatientScreen({ patient, onDone, onStage }: Props) {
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
        if (o.before_document_reference_id && o.tray?.result) {
          setOpenTray({ beforeId: o.before_document_reference_id, tray: o.tray.result });
          onStage?.('waiting', o.tray.result.tag.meal);
        }
      })
      .catch((e) => console.warn('open tray lookup failed', e));
    getIntake(patient.patient_id)
      .then(setIntake)
      .catch((e) => console.warn('intake lookup failed', e));
    // onStage is a fresh closure on every App render; the lookup belongs to the patient only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [patient.patient_id]);

  function refreshIntake() {
    getIntake(patient.patient_id)
      .then(setIntake)
      .catch((e) => console.warn('intake lookup failed', e));
  }

  async function takeAfterPhoto(source: PhotoSource = 'camera') {
    if (!openTray) return;
    try {
      const photo = await capturePlatePhoto(source);
      if (!photo) return;
      setPreviewUri(photo.previewUri);
      setTray(null);
      setStatus({ kind: 'busy', message: 'Nahrávám fotku po jídle…' });
      const stored = await uploadAfterPhoto(openTray.beforeId, photo);
      setStatus({ kind: 'busy', message: 'Odhaduji, kolik pacient snědl…' });
      const result = await waitForLeftovers(stored.document_reference_id);
      if (result.status === 'failed' || !result.result) {
        throw new Error(`Odhad se nepodařil: ${result.error ?? 'neznámá chyba'}`);
      }
      setLeftovers({ afterId: stored.document_reference_id, result: result.result, recipes: openTray.tray.recipes });
      onStage?.('ready', openTray.tray.tag.meal);
      setOpenTray(null);
      setStatus(
        result.result.needs_confirmation
          ? { kind: 'error', message: 'Zkontrolujte zvýrazněné složky' }
          : { kind: 'done', message: 'Odhad hotový · potvrďte nebo opravte' },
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
      setStatus({ kind: 'busy', message: 'Ukládám…' });
      const saved = await confirmLeftovers(leftovers.afterId, fractionsLeft);
      if (saved.result) setLeftovers({ ...leftovers, result: saved.result });
      setStatus({ kind: 'done', message: 'Uloženo do záznamu pacienta' });
      onStage?.('done', null);
      refreshIntake();
    } catch (e) {
      setStatus({ kind: 'error', message: e instanceof Error ? e.message : String(e) });
    }
  }

  async function takeTrayPhoto(source: PhotoSource = 'camera') {
    try {
      const photo = await capturePlatePhoto(source);
      if (!photo) return;
      setPreviewUri(photo.previewUri);
      setTray(null);
      setLeftovers(null);

      setStatus({ kind: 'busy', message: 'Nahrávám…' });
      const stored = await uploadPlatePhoto(patient.patient_id, photo);
      // Shows up in the terminal running `make mobile`.
      console.log('Plate photo stored in IRIS:', stored.document_reference_id);

      setStatus({ kind: 'busy', message: 'Čtu štítek na podnosu…' });
      const result = await waitForTray(stored.document_reference_id, (s) => {
        if (s.status === 'requested')
          setStatus({ kind: 'busy', message: 'Čtu štítek na podnosu… (první fotka může trvat minutu)' });
      });
      if (result.status === 'failed' || !result.result) {
        throw new Error(`Štítek se nepodařilo přečíst: ${result.error ?? 'neznámá chyba'}`);
      }
      setTray(result.result);
      if (result.result.ok) {
        setOpenTray({ beforeId: stored.document_reference_id, tray: result.result });
        onStage?.('waiting', result.result.tag.meal);
      }
      setStatus(
        result.result.ok
          ? { kind: 'done', message: 'Foto před jídlem uloženo · podnos přiřazen k jídelníčku' }
          : { kind: 'error', message: 'Štítek je potřeba potvrdit ručně' },
      );
    } catch (e) {
      const message = e instanceof Error ? e.message : String(e);
      console.error('Plate photo upload failed:', message);
      setStatus({ kind: 'error', message });
    }
  }

  const busy = status.kind === 'busy';
  const step = leftovers ? 'Kontrola' : openTray ? 'Návrat podnosu' : 'Nový výdej';

  return (
    <View style={styles.screen}>
      <TaskBar eyebrow={step} title={`Náramek …${patient.code.slice(-4)}`} onBack={onDone} />
      <ScrollView style={{ flex: 1 }} contentContainerStyle={styles.container} showsVerticalScrollIndicator={false}>
        {intake && intake.recent_meals.length > 0 && <IntakeLine intake={intake} />}

        {previewUri && !leftovers && <Image source={{ uri: previewUri }} style={styles.preview} />}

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
              Vydáno: {MEALS[openTray.tray.tag.meal ?? ''] ?? openTray.tray.tag.meal} {openTray.tray.tag.date}.{'\n'}
              Vyfoťte zbytky ze stejného úhlu, celý podnos shora.
            </Text>
          </View>
        )}

        {status.kind !== 'idle' && (
          <View style={styles.statusRow}>
            {busy && <ActivityIndicator color={c.primary} />}
            <Text style={[styles.status, status.kind === 'error' && styles.error]}>{status.message}</Text>
          </View>
        )}
      </ScrollView>

      <View style={styles.footer}>
        {openTray && (
          <>
            <Btn label="Vyfotit zbytky po jídle" kind="dark" onPress={busy ? () => undefined : () => takeAfterPhoto()} />
            <Btn
              label="Nahrát fotku zbytků ze souboru"
              kind="text"
              onPress={busy ? () => undefined : () => takeAfterPhoto('library')}
            />
          </>
        )}
        <Btn
          label={openTray ? 'Nový podnos (před jídlem)' : 'Vyfotit podnos před jídlem'}
          kind={openTray ? 'secondary' : 'dark'}
          onPress={busy ? () => undefined : () => takeTrayPhoto()}
        />
        <Btn
          label="Nahrát fotku podnosu ze souboru"
          kind="text"
          onPress={busy ? () => undefined : () => takeTrayPhoto('library')}
        />
      </View>
    </View>
  );
}

function IntakeLine({ intake }: { intake: IntakeSummary }) {
  const meals = intake.recent_meals
    .map((m) => (m.energy_percent == null ? '?' : `${Math.round(m.energy_percent)} %`))
    .join(' · ');
  return (
    <Banner kind={intake.low_intake ? 'danger' : 'neutral'}>
      {intake.low_intake && <Text style={styles.intakeAlert}>⚠ Nízký příjem · informujte sestru / nutričního terapeuta</Text>}
      <Text style={[styles.intakeText, intake.low_intake && { color: c.dangerText }]}>Poslední jídla (snědená energie): {meals}</Text>
    </Banner>
  );
}

function TrayResult({ tray }: { tray: TrayMatch }) {
  const { tag, totals } = tray;
  return (
    <View style={styles.result}>
      <Text style={styles.resultTitle}>
        {MEALS[tag.meal ?? ''] ?? tag.meal ?? '?'} · dieta {tag.diet ?? '?'} · {tag.date ?? '?'}
      </Text>
      {tray.recipes.map((r) => (
        <Text key={`${r.meal}-${r.name}`} style={styles.resultLine}>
          • {r.name} ({Math.round(r.energy_kj)} kJ)
        </Text>
      ))}
      {tray.recipes.length > 0 && (
        <Text style={styles.resultTotals}>
          Podáno {Math.round(totals.energy_kj ?? 0)} kJ · bílkoviny {totals.protein_g ?? 0} g · sacharidy {totals.carbs_g ?? 0} g · tuky{' '}
          {totals.fat_g ?? 0} g
        </Text>
      )}
      {tray.warnings.map((w) => (
        <Text key={w} style={styles.warning}>
          ⚠ {w}
        </Text>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: c.bg },
  container: { padding: 16, gap: 12, paddingBottom: 24 },
  footer: { padding: 16, paddingTop: 10, gap: 10, borderTopWidth: 1, borderTopColor: c.line, backgroundColor: c.bg },
  guide: { flexDirection: 'row', gap: 12, alignItems: 'center', backgroundColor: c.surface, borderRadius: 16, borderWidth: 1, borderColor: c.line, padding: 10 },
  guideImage: { width: 84, height: 112, borderRadius: 10, backgroundColor: c.photo },
  guideText: { flex: 1, color: c.text, fontSize: 14 },
  intakeText: { fontSize: 13, color: c.text2 },
  intakeAlert: { fontSize: 14, color: c.dangerText, fontWeight: '700' },
  preview: { width: '100%', aspectRatio: 4 / 3, borderRadius: 16, backgroundColor: c.photo },
  statusRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  status: { flex: 1, color: c.text },
  error: { color: c.dangerText, fontWeight: '600' },
  result: { backgroundColor: c.surface, borderRadius: 16, borderWidth: 1, borderColor: c.line, padding: 12, gap: 4 },
  resultTitle: { fontSize: 16, fontWeight: '700', marginBottom: 4, color: c.text },
  resultLine: { fontSize: 14, color: c.text },
  resultTotals: { fontSize: 13, color: c.text2, marginTop: 6 },
  warning: { fontSize: 13, color: c.warnText },
});
