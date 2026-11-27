import { CameraView, useCameraPermissions, type BarcodeScanningResult } from 'expo-camera';
import { useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import { getOrCreatePatient, isWristbandCode, type Patient } from './fhir';

type Props = { onPatient: (patient: Patient) => void };

export function ScanScreen({ onPatient }: Props) {
  const [permission, requestPermission] = useCameraPermissions();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // onBarcodeScanned fires many times per second while a code is in view.
  const handling = useRef(false);

  async function onScanned({ data }: BarcodeScanningResult) {
    if (handling.current) return;
    const code = data.trim();
    if (!isWristbandCode(code)) {
      setError('That QR code is not a patient wristband');
      return;
    }
    handling.current = true;
    setBusy(true);
    setError(null);
    try {
      const patient = await getOrCreatePatient(code);
      console.log('Patient for wristband', code, '->', `Patient/${patient.id}`);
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

  if (!permission) return <View style={styles.center} />;

  if (!permission.granted) {
    return (
      <View style={styles.center}>
        <Text style={styles.text}>The camera is needed to scan the patient's wristband.</Text>
        <Pressable style={styles.button} onPress={requestPermission}>
          <Text style={styles.buttonText}>Allow camera</Text>
        </Pressable>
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
        <Text style={styles.hint}>Scan the patient's wristband</Text>
        {busy && <ActivityIndicator color="#fff" />}
        {error && <Text style={styles.error}>{error}</Text>}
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
});
