import { CameraView, useCameraPermissions, type BarcodeScanningResult } from 'expo-camera';
import { Alert, Button, Card, Spinner, Typography } from 'heroui-native';
import { useRef, useState } from 'react';
import { View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { isWristbandCode, resolvePatient, type Patient } from './api';
import { Page, TopBar } from './layout';

type Props = {
  title: string; // e.g. "Naskenujte náramek pacienta" (nurse) / "Propojte svůj náramek" (patient)
  hint?: string;
  onPatient: (patient: Patient) => void;
  onCancel?: () => void;
};

// Wristband QR scanner: resolves the code to a FHIR Patient (created on first scan).
export function ScanScreen({ title, hint, onPatient, onCancel }: Props) {
  const [permission, requestPermission] = useCameraPermissions();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const insets = useSafeAreaInsets();
  // onBarcodeScanned fires many times per second while a code is in view.
  const handling = useRef(false);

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
      console.log('Patient for wristband', code, '->', `Patient/${patient.patient_id}`);
      onPatient(patient);
    } catch (e) {
      const message = e instanceof Error ? e.message : String(e);
      console.error('Patient lookup failed:', message);
      setError('Nepodařilo se načíst. Zkuste znovu.');
      handling.current = false;
    } finally {
      setBusy(false);
    }
  }

  if (!permission) return <View className="flex-1 bg-background" />;

  if (!permission.granted) {
    return (
      <View className="flex-1 bg-background">
        <TopBar onBack={onCancel} title={onCancel ? title : undefined} />
        <Page>
          <Typography.Heading type="h3">{title}</Typography.Heading>
          <Typography color="muted">Ke skenování je potřeba fotoaparát.</Typography>
          <Button onPress={requestPermission}>Povolit fotoaparát</Button>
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
            <Card.Title>{title}</Card.Title>
            {hint && <Card.Description>{hint}</Card.Description>}
            {busy && <Spinner />}
            {error && (
              <Alert status="danger">
                <Alert.Indicator />
                <Alert.Content>
                  <Alert.Title>{error}</Alert.Title>
                </Alert.Content>
              </Alert>
            )}
          </Card.Body>
          {onCancel && (
            <Card.Footer>
              <Button variant="ghost" onPress={onCancel}>
                Zpět
              </Button>
            </Card.Footer>
          )}
        </Card>
      </View>
    </View>
  );
}
