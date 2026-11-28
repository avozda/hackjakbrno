import { CameraView, useCameraPermissions, type BarcodeScanningResult } from 'expo-camera';
import { useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import { isWristbandCode, resolvePatient, type Patient } from './api';

type Props = { onPatient: (patient: Patient) => void; onCancel?: () => void };

export function ScanScreen({ onPatient, onCancel }: Props) {
  const [permission, requestPermission] = useCameraPermissions();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // onBarcodeScanned fires many times per second while a code is in view.
  const handling = useRef(false);

  async function onScanned({ data }: BarcodeScanningResult) {
    if (handling.current) return;
    const code = data.trim();
    if (!isWristbandCode(code)) {
      setError('Tento QR kód není náramek pacienta. Nic se neuložilo, naskenujte náramek znovu.');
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
      setError(message);
      handling.current = false;
    } finally {
      setBusy(false);
    }
  }

  const cancel = onCancel && (
    <Pressable accessibilityRole="button" onPress={onCancel} style={styles.cancel}>
      <Text style={styles.cancelText}>‹ Zpět</Text>
    </Pressable>
  );

  if (!permission) return <View style={styles.center} />;

  if (!permission.granted) {
    return (
      <View style={styles.center}>
        <Text style={styles.text}>Ke skenování náramku pacienta je potřeba fotoaparát.</Text>
        <Pressable style={styles.button} onPress={requestPermission}>
          <Text style={styles.buttonText}>Povolit fotoaparát</Text>
        </Pressable>
        {cancel}
      </View>
    );
  }

  return (
    <View style={styles.container}>
      <CameraView
        style={StyleSheet.absoluteFill}
        facing="back"
        barcodeScannerSettings={{ barcodeTypes: ['qr'] }}
        onBarcodeScanned={busy ? undefined : onScanned}
      />
      <View style={styles.overlay}>
        <Text style={styles.hint}>Naskenujte náramek pacienta</Text>
        {busy && <ActivityIndicator color="#fff" />}
        {error && <Text style={styles.error}>{error}</Text>}
        {cancel}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#000' },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 16, padding: 24 },
  text: { textAlign: 'center', fontSize: 16 },
  overlay: {
    position: 'absolute',
    left: 16,
    right: 16,
    bottom: 64,
    alignItems: 'center',
    gap: 12,
    padding: 16,
    borderRadius: 12,
    backgroundColor: 'rgba(0,0,0,0.6)',
  },
  hint: { color: '#fff', fontSize: 17, fontWeight: '600' },
  error: { color: '#ff8a80', textAlign: 'center' },
  button: { backgroundColor: '#1f6feb', paddingVertical: 14, paddingHorizontal: 32, borderRadius: 999 },
  buttonText: { color: '#fff', fontSize: 17, fontWeight: '600' },
  cancel: { minHeight: 48, justifyContent: 'center', paddingHorizontal: 16 },
  cancelText: { color: '#83D8B6', fontSize: 16, fontWeight: '700' },
});
