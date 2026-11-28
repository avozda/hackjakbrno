import * as Haptics from 'expo-haptics';
import { Spinner } from 'heroui-native';
import { useCallback, useEffect, useState } from 'react';
import { View } from 'react-native';

import { getOpenTray, uploadAfterPhoto, uploadPlatePhoto, waitForTray, type Patient } from '../api';
import { capturePlatePhoto } from '../photo';
import { ScanScreen } from '../ScanScreen';
import { loadPairedPatient, savePairedPatient, shortCode } from '../storage';
import { friendlyError } from '../text';
import { PatientAfterView, PatientDoneView, PatientHomeView } from './views';

// Patient view: pair the wristband once (kept on the phone), then per meal:
// Domů -> photo before -> photo after -> "Fotky odeslány ke kontrole". No numbers or warnings;
// the nurse reviews the estimate.
type Step =
  | { name: 'loading' }
  | { name: 'pair' }
  | { name: 'home' }
  | { name: 'after'; beforeId: string; beforeUri: string | null }
  | { name: 'done'; beforeUri: string | null; afterUri: string };

export function PatientApp({ onSwitchRole }: { onSwitchRole: () => void }) {
  const [patient, setPatient] = useState<Patient | null>(null);
  const [step, setStep] = useState<Step>({ name: 'loading' });
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // A meal whose before photo was sent earlier (app closed in between) resumes at the after photo.
  const goHome = useCallback(async (p: Patient) => {
    setStep({ name: 'home' });
    try {
      const open = await getOpenTray(p.patient_id);
      if (open.before_document_reference_id) setStep({ name: 'after', beforeId: open.before_document_reference_id, beforeUri: null });
    } catch (e) {
      console.warn('open tray lookup failed', e);
    }
  }, []);

  useEffect(() => {
    loadPairedPatient()
      .then((p) => {
        setPatient(p);
        if (p) goHome(p);
        else setStep({ name: 'pair' });
      })
      .catch(() => setStep({ name: 'pair' }));
  }, [goHome]);

  async function paired(p: Patient) {
    await savePairedPatient(p);
    setPatient(p);
    goHome(p);
  }

  async function takeBefore() {
    if (!patient) return;
    setError(null);
    try {
      const photo = await capturePlatePhoto();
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
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => undefined);
      setStep({ name: 'after', beforeId: stored.document_reference_id, beforeUri: photo.previewUri });
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setBusy(null);
    }
  }

  async function takeAfter(beforeId: string, beforeUri: string | null) {
    setError(null);
    try {
      const photo = await capturePlatePhoto();
      if (!photo) return;
      setBusy('Odesílám…');
      await uploadAfterPhoto(beforeId, photo);
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => undefined);
      setStep({ name: 'done', beforeUri, afterUri: photo.previewUri });
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setBusy(null);
    }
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
        hint="Jen poprvé. Kód se uloží v telefonu."
        onPatient={paired}
        onCancel={patient ? () => goHome(patient) : undefined}
        exit={patient ? undefined : { label: 'Přepnout zobrazení', onPress: onSwitchRole }}
      />
    );
  }

  if (step.name === 'after') {
    return (
      <PatientAfterView
        patient={patient}
        beforeUri={step.beforeUri}
        busy={busy}
        error={error}
        onPhoto={() => takeAfter(step.beforeId, step.beforeUri)}
        onBack={() => {
          setError(null);
          setStep({ name: 'home' });
        }}
      />
    );
  }

  if (step.name === 'done') {
    return <PatientDoneView beforeUri={step.beforeUri} afterUri={step.afterUri} onDone={() => goHome(patient)} />;
  }

  return (
    <PatientHomeView
      patient={patient}
      busy={busy}
      error={error}
      onPhoto={takeBefore}
      onChangeWristband={() => setStep({ name: 'pair' })}
      onSwitchRole={onSwitchRole}
    />
  );
}
