import { CameraView, useCameraPermissions, type BarcodeScanningResult } from 'expo-camera';
import * as Haptics from 'expo-haptics';
import { Button, Card, Spinner, Typography } from 'heroui-native';
import { useEffect, useRef, useState } from 'react';
import { Image, Linking, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { isWristbandCode, resolvePatient, type Patient } from './api';
import { Notice, Page, TopBar } from './layout';
import { Mascot } from './Mascot';
import { friendlyError } from './text';

type Props = {
  title: string; // e.g. "Naskenujte náramek pacienta" (nurse) / "Propojte svůj náramek" (patient)
  hint?: string;
  onPatient: (patient: Patient) => void;
  onCancel?: () => void; // back to where the scan was started from
  exit?: { label: string; onPress: () => void }; // way out when the scan is the first screen
  // Explainer before the camera opens (patient pairing): where the wristband is and what it's for.
  intro?: { text: string; image: number; imageLabel: string };
};

// Wristband QR scanner: resolves the code to a FHIR Patient (created on first scan).
export function ScanScreen({ title, hint, onPatient, onCancel, exit, intro }: Props) {
  const [introOpen, setIntroOpen] = useState(!!intro);
  const [permission, requestPermission] = useCameraPermissions();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const insets = useSafeAreaInsets();
  // onBarcodeScanned fires many times per second while a code is in view.
  const handling = useRef(false);

  // An error about a wrong code should not linger once the camera has moved on.
  useEffect(() => {
    if (!error) return;
    const timer = setTimeout(() => setError(null), 4000);
    return () => clearTimeout(timer);
  }, [error]);

  async function onScanned({ data }: BarcodeScanningResult) {
    if (handling.current) return;
    const code = data.trim();
    if (!isWristbandCode(code)) {
      setError('Tohle není náramek pacienta.');
      return;
    }
    handling.current = true;
    setBusy(true);
    setError(null);
    try {
      const patient = await resolvePatient(code);
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => undefined);
      onPatient(patient);
    } catch (e) {
      setError(friendlyError(e));
      handling.current = false;
    } finally {
      setBusy(false);
    }
  }

  const exits = (
    <>
      {onCancel && (
        <Button variant="ghost" onPress={onCancel}>
          Zpět
        </Button>
      )}
      {exit && (
        <Button variant="ghost" onPress={exit.onPress}>
          {exit.label}
        </Button>
      )}
    </>
  );

  if (intro && introOpen) {
    return (
      <View className="flex-1 bg-background">
        <TopBar onBack={onCancel} />
        <Page
          footer={
            <>
              <Button size="lg" onPress={() => setIntroOpen(false)}>
                <Button.Label>Naskenovat náramek</Button.Label>
              </Button>
              {exits}
            </>
          }
        >
          <Image
            source={intro.image}
            accessible
            accessibilityLabel={intro.imageLabel}
            resizeMode="cover"
            className="w-full rounded-3xl"
            style={{ aspectRatio: 4 / 3 }}
          />
          <Typography.Heading type="h3">{title}</Typography.Heading>
          <Typography color="muted">{intro.text}</Typography>
        </Page>
      </View>
    );
  }

  if (!permission) return <View className="flex-1 bg-background" />;

  if (!permission.granted) {
    return (
      <View className="flex-1 bg-background">
        <TopBar onBack={onCancel} />
        <Page footer={exit || onCancel ? exits : undefined}>
          <View className="items-center pt-2">
            <Mascot mood="photo" size={120} />
          </View>
          <Typography.Heading type="h3">{title}</Typography.Heading>
          <Typography color="muted">Ke skenování je potřeba fotoaparát.</Typography>
          {permission.canAskAgain ? (
            <Button onPress={requestPermission}>Povolit fotoaparát</Button>
          ) : (
            <Button onPress={() => Linking.openSettings()}>Otevřít nastavení</Button>
          )}
        </Page>
      </View>
    );
  }

  return (
    <View className="flex-1 bg-black">
      <CameraView
        style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 }}
        facing="back"
        barcodeScannerSettings={{ barcodeTypes: ['qr'] }}
        onBarcodeScanned={busy ? undefined : onScanned}
      />
      <View className="flex-1 items-center justify-center">
        <View className="size-56 rounded-3xl border-2 border-white" />
      </View>
      <View className="px-4" style={{ paddingBottom: insets.bottom + 16 }}>
        <Card>
          <Card.Body className="gap-3">
            <View className="flex-row items-center gap-3">
              <Mascot mood={busy ? 'thinking' : 'photo'} size={56} />
              <View className="flex-1 gap-1">
                <Card.Title>{title}</Card.Title>
                {hint && <Card.Description>{hint}</Card.Description>}
              </View>
            </View>
            {busy && <Spinner />}
            {error && <Notice status="danger">{error}</Notice>}
          </Card.Body>
          {(onCancel || exit) && <Card.Footer className="flex-row gap-2">{exits}</Card.Footer>}
        </Card>
      </View>
    </View>
  );
}
