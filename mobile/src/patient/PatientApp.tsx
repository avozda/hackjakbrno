import * as Haptics from 'expo-haptics';
import { Avatar, Button, Card, Chip, Spinner, Typography } from 'heroui-native';
import { useCallback, useEffect, useState } from 'react';
import { Image, View } from 'react-native';

import { getOpenTray, uploadAfterPhoto, uploadPlatePhoto, waitForTray, type Patient } from '../api';
import { Icon } from '../icons';
import { Notice, Page, TopBar } from '../layout';
import { capturePlatePhoto } from '../photo';
import { ScanScreen } from '../ScanScreen';
import { loadPairedPatient, savePairedPatient, shortCode } from '../storage';
import { friendlyError } from '../text';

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

  const errorAlert = error && <Notice status="danger">{error}</Notice>;

  if (step.name === 'after') {
    return (
      <View className="flex-1 bg-background">
        <TopBar onBack={() => { setError(null); setStep({ name: 'home' }); }} title={`Pacient ${shortCode(patient.code)}`} right={<Chip size="sm" variant="soft">2 / 2</Chip>} />
        <Page
          footer={
            <Button size="lg" isDisabled={!!busy} onPress={() => takeAfter(step.beforeId, step.beforeUri)}>
              {busy ? <Spinner color="#ffffff" /> : <Icon name="camera" tone="accent-foreground" />}
              <Button.Label>{busy ?? 'Vyfotit po jídle'}</Button.Label>
            </Button>
          }
        >
          <Typography.Heading type="h3">Foto po jídle</Typography.Heading>
          <Card>
            <Card.Body className="flex-row items-center gap-3">
              {step.beforeUri ? (
                <Image source={{ uri: step.beforeUri }} className="size-14 rounded-xl" />
              ) : (
                <Icon name="check" tone="success" />
              )}
              <View className="flex-1">
                <Card.Title>Foto před jídlem odesláno</Card.Title>
                <Card.Description>Po jídle vyfoťte stejný podnos i se zbytky.</Card.Description>
              </View>
            </Card.Body>
          </Card>
          {errorAlert}
        </Page>
      </View>
    );
  }

  if (step.name === 'done') {
    return (
      <View className="flex-1 bg-background">
        <TopBar />
        <Page scroll={false} footer={<Button size="lg" onPress={() => goHome(patient)}>Hotovo</Button>}>
          <View className="flex-1 items-center justify-center gap-4 pt-24">
            <View className="size-24 items-center justify-center rounded-full bg-success/15">
              <Icon name="check" size={48} tone="success" />
            </View>
            <Typography.Heading type="h3" align="center" accessibilityRole="alert">
              Fotky odeslány ke kontrole
            </Typography.Heading>
            <View className="flex-row gap-2">
              {step.beforeUri && <Image source={{ uri: step.beforeUri }} className="size-16 rounded-xl" accessibilityLabel="Foto před jídlem" />}
              <Image source={{ uri: step.afterUri }} className="size-16 rounded-xl" accessibilityLabel="Foto po jídle" />
            </View>
          </View>
        </Page>
      </View>
    );
  }

  return (
    <View className="flex-1 bg-background">
      <TopBar />
      <Page
        footer={
          <>
            <Button size="lg" isDisabled={!!busy} onPress={takeBefore}>
              {busy ? <Spinner color="#ffffff" /> : <Icon name="camera" tone="accent-foreground" />}
              <Button.Label>{busy ?? 'Vyfotit jídlo'}</Button.Label>
            </Button>
            <Typography type="body-sm" color="muted" align="center">
              Před jídlem a po jídle
            </Typography>
          </>
        }
      >
        <Typography.Heading type="h3">Dobrý den</Typography.Heading>
        <Card>
          <Card.Body className="flex-row items-center gap-3">
            <Avatar alt="Pacient">
              <Avatar.Fallback />
            </Avatar>
            <View className="flex-1">
              <Card.Title>Pacient {shortCode(patient.code)}</Card.Title>
              <Card.Description>Uloženo v telefonu</Card.Description>
            </View>
            <Button variant="ghost" size="sm" onPress={() => setStep({ name: 'pair' })}>
              Změnit
            </Button>
          </Card.Body>
        </Card>
        {errorAlert}
        <Button variant="ghost" size="sm" onPress={onSwitchRole} className="self-start">
          Přepnout zobrazení
        </Button>
      </Page>
    </View>
  );
}
