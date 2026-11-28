import * as Haptics from 'expo-haptics';
import { Spinner } from 'heroui-native';
import { useEffect, useState } from 'react';
import { View } from 'react-native';

import { photoImageUrl, uploadAfterPhoto, uploadPlatePhoto, waitForTray, type Patient } from '../api';
import { mealsNewestFirst, usePatientData } from '../nurse/intake';
import { capturePlatePhoto, type CapturedPhoto } from '../photo';
import { ScanScreen } from '../ScanScreen';
import { loadPairedPatient, savePairedPatient } from '../storage';
import { friendlyError } from '../text';
import { PatientHomeView, PatientProfileView, PatientResultView } from './views';

// Patient view: pair the wristband once (kept on the phone), then everything happens on the
// home page: photo before the meal -> step 1 ticked -> photo after the meal -> result screen.
// The served tray waiting for its after photo comes from the server, so closing the app in
// between (or a failed upload) always leads back to the after photo on the home page.
type Step =
  | { name: 'loading' }
  | { name: 'pair' }
  | { name: 'home' }
  | { name: 'profile' }
  | { name: 'result'; beforeId: string; photo: CapturedPhoto; status: 'sending' | 'sent' | 'failed'; message?: string };

type Waiting = { beforeId: string; meal: string | null };

const success = () => Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => undefined);

export function PatientApp({ onSwitchRole }: { onSwitchRole: () => void }) {
  const [patient, setPatient] = useState<Patient | null>(null);
  const [step, setStep] = useState<Step>({ name: 'loading' });
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // What this session knows before the next reload: a before photo just sent / a meal just finished.
  const [justSent, setJustSent] = useState<Waiting | null>(null);
  const [finishedId, setFinishedId] = useState<string | null>(null);
  const data = usePatientData(patient?.patient_id ?? null);

  useEffect(() => {
    loadPairedPatient()
      .then((p) => {
        setPatient(p);
        setStep(p ? { name: 'home' } : { name: 'pair' });
      })
      .catch(() => setStep({ name: 'pair' }));
  }, []);

  const open = data.openTray;
  const fromServer: Waiting | null = open?.before_document_reference_id
    ? { beforeId: open.before_document_reference_id, meal: open.tray?.result?.tag.meal ?? null }
    : null;
  const candidate = justSent ?? fromServer;
  const waiting = candidate && candidate.beforeId !== finishedId ? candidate : null;

  async function paired(p: Patient) {
    await savePairedPatient(p);
    setJustSent(null);
    setFinishedId(null);
    setPatient(p);
    setStep({ name: 'home' });
  }

  async function takeBefore() {
    if (!patient) return;
    setError(null);
    try {
      const photo = await capturePlatePhoto({ title: 'Foto před jídlem' });
      if (!photo) return;
      setBusy('Odesílám…');
      const stored = await uploadPlatePhoto(patient.patient_id, photo);
      // Check now that the tray tag is readable: otherwise the after photo could never be
      // accepted and the patient would be stuck after the meal.
      setBusy('Kontroluji fotku… chvíli to trvá');
      const tray = await waitForTray(stored.document_reference_id);
      if (tray.status === 'failed' || !tray.result?.ok || tray.result.recipes.length === 0) {
        setError('Na fotce není čitelný štítek. Vyfoťte celý podnos i se štítkem.');
        return;
      }
      success();
      setJustSent({ beforeId: stored.document_reference_id, meal: tray.result.tag.meal ?? null });
      data.reload();
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setBusy(null);
    }
  }

  async function sendAfter(beforeId: string, photo: CapturedPhoto) {
    setStep({ name: 'result', beforeId, photo, status: 'sending' });
    try {
      await uploadAfterPhoto(beforeId, photo);
      success();
      setFinishedId(beforeId);
      setJustSent(null);
      setStep({ name: 'result', beforeId, photo, status: 'sent' });
    } catch (e) {
      setStep({ name: 'result', beforeId, photo, status: 'failed', message: friendlyError(e) });
    }
  }

  async function takeAfter(beforeId: string) {
    setError(null);
    const photo = await capturePlatePhoto({ ghostUri: photoImageUrl(beforeId), title: 'Foto po jídle' }).catch(() => null);
    if (photo) await sendAfter(beforeId, photo);
  }

  function home() {
    setError(null);
    setStep({ name: 'home' });
    data.reload();
  }

  if (step.name === 'loading') {
    return (
      <View className="flex-1 items-center justify-center bg-background">
        <Spinner />
      </View>
    );
  }

  if (step.name === 'pair' || !patient) {
    return (
      <ScanScreen
        title="Propojte svůj náramek"
        hint="Kód se uloží v telefonu na 7 dní."
        onPatient={paired}
        onCancel={patient ? () => setStep({ name: 'home' }) : undefined}
        exit={patient ? undefined : { label: 'Přepnout zobrazení', onPress: onSwitchRole }}
      />
    );
  }

  if (step.name === 'profile') {
    return (
      <PatientProfileView
        patient={patient}
        onBack={() => setStep({ name: 'home' })}
        onScanAnother={() => setStep({ name: 'pair' })}
        onSwitchRole={onSwitchRole}
      />
    );
  }

  if (step.name === 'result') {
    return (
      <PatientResultView
        status={step.status}
        afterUri={step.photo.previewUri}
        message={step.message}
        onRetry={() => sendAfter(step.beforeId, step.photo)}
        onRetake={() => takeAfter(step.beforeId)}
        onHome={home}
      />
    );
  }

  return (
    <PatientHomeView
      patient={patient}
      waiting={waiting}
      meals={mealsNewestFirst(data.intake)}
      busy={busy}
      error={error ?? data.error}
      refreshing={data.refreshing}
      onRefresh={data.reload}
      onPhoto={waiting ? () => takeAfter(waiting.beforeId) : takeBefore}
      onProfile={() => setStep({ name: 'profile' })}
    />
  );
}
