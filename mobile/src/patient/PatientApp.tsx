import * as Haptics from 'expo-haptics';
import { useEffect, useState } from 'react';

import {
  discardAfterPhoto,
  photoImageUrl,
  uploadAfterPhoto,
  uploadPlatePhoto,
  waitForLeftovers,
  waitForTray,
  type IntakeMeal,
  type Patient,
} from '../api';
import { useDebugHook } from '../dev/debug/hooks';
import { t } from '../i18n';
import { MascotLoading } from '../Mascot';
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
  | {
      name: 'result';
      beforeId: string;
      meal: string | null;
      photo: CapturedPhoto;
      status: 'sending' | 'sent' | 'failed';
      message?: string;
      afterId?: string;
      differentTray?: boolean; // the model thinks the after photo shows another tray
    };

type Waiting = { beforeId: string; meal: string | null };

// The server writes the meal's intake a few seconds after the after photo (background estimate),
// so a finished meal is shown at once from here and the list reloads until the server has it.
const SYNC_EVERY_MS = 3000;
const SYNC_FOR_MS = 90_000;

const success = () => Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => undefined);

export function PatientApp({ onSwitchRole }: { onSwitchRole: () => void }) {
  const [patient, setPatient] = useState<Patient | null>(null);
  const [step, setStep] = useState<Step>({ name: 'loading' });
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // What this session knows before the next reload: a before photo just sent / a meal just finished.
  const [justSent, setJustSent] = useState<Waiting | null>(null);
  const [finishedId, setFinishedId] = useState<string | null>(null);
  const [sentMeals, setSentMeals] = useState<IntakeMeal[]>([]);
  // Photos in a row that could not be used; from the second one the home page offers the guide.
  const [fails, setFails] = useState(0);
  const failed = () => setFails((n) => n + 1);
  const [helpShownAt, setHelpShownAt] = useState(0); // the guide opens by itself once per new failure
  useDebugHook('addMeal', (m) => setSentMeals((list) => [m, ...list]));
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

  const serverMeals = mealsNewestFirst(data.intake);
  const unsynced = sentMeals.filter(
    (m) => !serverMeals.some((s) => s.before_document_reference_id === m.before_document_reference_id),
  );
  const meals = [...unsynced, ...serverMeals];

  // Debug-menu fake meals (no server id) never arrive from the server: don't wait for them.
  const syncing = unsynced.some((m) => !m.before_document_reference_id?.startsWith('plonk-'));
  const { reloadQuietly } = data;
  useEffect(() => {
    if (!syncing) return;
    const started = Date.now();
    const timer = setInterval(() => {
      if (Date.now() - started > SYNC_FOR_MS) clearInterval(timer);
      else reloadQuietly();
    }, SYNC_EVERY_MS);
    return () => clearInterval(timer);
  }, [syncing, reloadQuietly]);

  async function paired(p: Patient) {
    await savePairedPatient(p);
    setJustSent(null);
    setFinishedId(null);
    setSentMeals([]);
    setPatient(p);
    setStep({ name: 'home' });
  }

  async function takeBefore() {
    if (!patient) return;
    setError(null);
    try {
      // busy from the moment the photo is taken: preparing it takes a second before the upload starts
      const photo = await capturePlatePhoto({ title: t('common.photoBefore'), onTaken: () => setBusy(t('patient.sending')) });
      if (!photo) return;
      const stored = await uploadPlatePhoto(patient.patient_id, photo);
      // Check now that the tray tag is readable: otherwise the after photo could never be
      // accepted and the patient would be stuck after the meal.
      setBusy(t('patient.checking'));
      const tray = await waitForTray(stored.document_reference_id);
      if (tray.status === 'failed' || !tray.result?.ok || tray.result.recipes.length === 0) {
        setError(t('patient.noTag'));
        failed();
        return;
      }
      success();
      setFails(0);
      setJustSent({ beforeId: stored.document_reference_id, meal: tray.result.tag.meal ?? null });
      data.reload();
    } catch (e) {
      setError(friendlyError(e));
      failed();
    } finally {
      setBusy(null);
    }
  }

  async function sendAfter(beforeId: string, meal: string | null, photo: CapturedPhoto) {
    setStep({ name: 'result', beforeId, meal, photo, status: 'sending' });
    try {
      const after = await uploadAfterPhoto(beforeId, photo);
      success();
      setFails(0);
      const sent: IntakeMeal = {
        at: new Date().toISOString(),
        energy_percent: null,
        protein_percent: null,
        status: 'preliminary',
        meal,
        before_document_reference_id: beforeId,
        after_document_reference_id: after.document_reference_id,
      };
      setSentMeals((list) => [sent, ...list.filter((m) => m.before_document_reference_id !== beforeId)]);
      setFinishedId(beforeId);
      setJustSent(null);
      const afterId = after.document_reference_id;
      setStep({ name: 'result', beforeId, meal, photo, status: 'sent', afterId });
      // A quiet check while the patient still looks at "sent": a different tray gets a small warning.
      waitForLeftovers(afterId)
        .then((r) => {
          if (r.result?.same_tray !== false) return;
          setStep((s) => (s.name === 'result' && s.afterId === afterId ? { ...s, differentTray: true } : s));
        })
        .catch(() => undefined);
    } catch (e) {
      setStep({ name: 'result', beforeId, meal, photo, status: 'failed', message: friendlyError(e) });
      failed();
    }
  }

  async function takeAfter(beforeId: string, meal: string | null) {
    setError(null);
    const photo = await capturePlatePhoto({
      ghostUri: photoImageUrl(beforeId),
      title: t('common.photoAfter'),
      onTaken: () => setBusy(t('patient.sending')),
    }).catch(() => null);
    const sending = photo ? sendAfter(beforeId, meal, photo) : null; // switches to the result screen at once
    setBusy(null);
    await sending;
  }

  // The after photo showed another tray: take it again, then drop the wrong estimate and send.
  async function retakeWrongAfter(beforeId: string, afterId: string, meal: string | null) {
    const photo = await capturePlatePhoto({ ghostUri: photoImageUrl(beforeId), title: t('common.photoAfter') }).catch(() => null);
    if (!photo) return;
    try {
      await discardAfterPhoto(afterId, 'after');
    } catch (e) {
      setStep({ name: 'result', beforeId, meal, photo, status: 'failed', message: friendlyError(e) });
      return;
    }
    await sendAfter(beforeId, meal, photo);
  }

  function home() {
    setError(null);
    setStep({ name: 'home' });
    data.reload();
  }

  if (step.name === 'loading') return <MascotLoading />;

  if (step.name === 'pair' || !patient) {
    return (
      <ScanScreen
        title={t('scan.patientTitle')}
        hint={t('scan.patientHint')}
        intro={{
          text: t('scan.patientIntro'),
          image: require('../../assets/guide/wristband.jpg'),
          imageLabel: t('common.wristbandImage'),
        }}
        onPatient={paired}
        onCancel={patient ? () => setStep({ name: 'home' }) : undefined}
        exit={patient ? undefined : { label: t('common.switchView'), onPress: onSwitchRole }}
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
        onRetry={() => sendAfter(step.beforeId, step.meal, step.photo)}
        onRetake={() => takeAfter(step.beforeId, step.meal)}
        differentTray={!!step.differentTray}
        onRetakeWrong={() => step.afterId && retakeWrongAfter(step.beforeId, step.afterId, step.meal)}
        onHome={home}
      />
    );
  }

  return (
    <PatientHomeView
      patient={patient}
      waiting={waiting}
      meals={meals}
      busy={busy}
      error={error ?? data.error}
      refreshing={data.refreshing}
      onRefresh={data.reload}
      onPhoto={waiting ? () => takeAfter(waiting.beforeId, waiting.meal) : takeBefore}
      onProfile={() => setStep({ name: 'profile' })}
      needsHelp={fails >= 2}
      openHelp={fails >= 2 && helpShownAt !== fails}
      onHelpOpened={() => setHelpShownAt(fails)}
    />
  );
}
