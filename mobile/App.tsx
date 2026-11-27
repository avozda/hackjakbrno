import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import * as ImagePicker from 'expo-image-picker';
import { StatusBar } from 'expo-status-bar';
import { useState } from 'react';
import { ActivityIndicator, Image, Pressable, StyleSheet, Text, View } from 'react-native';

import { uploadPlatePhoto } from './src/fhir';

// Long edge of the uploaded image. Enough for a plate, keeps uploads to a few hundred KB.
const MAX_EDGE = 1280;

type Status =
  | { kind: 'idle' }
  | { kind: 'busy'; message: string }
  | { kind: 'done'; message: string }
  | { kind: 'error'; message: string };

export default function App() {
  const [status, setStatus] = useState<Status>({ kind: 'idle' });
  const [previewUri, setPreviewUri] = useState<string | null>(null);

  async function takePhoto() {
    const permission = await ImagePicker.requestCameraPermissionsAsync();
    if (!permission.granted) {
      setStatus({ kind: 'error', message: 'Camera permission denied' });
      return;
    }

    const result = await ImagePicker.launchCameraAsync({ mediaTypes: ['images'], quality: 1 });
    if (result.canceled) return;
    const asset = result.assets[0];
    setPreviewUri(asset.uri);

    try {
      setStatus({ kind: 'busy', message: 'Preparing photo…' });
      const landscape = asset.width >= asset.height;
      const context = ImageManipulator.manipulate(asset.uri).resize(
        landscape ? { width: Math.min(MAX_EDGE, asset.width) } : { height: Math.min(MAX_EDGE, asset.height) },
      );
      const image = await context.renderAsync();
      const saved = await image.saveAsync({ format: SaveFormat.JPEG, compress: 0.7, base64: true });
      if (!saved.base64) throw new Error('Image manipulator returned no Base64 data');

      setStatus({ kind: 'busy', message: 'Uploading to IRIS…' });
      const documentReference = await uploadPlatePhoto({
        base64: saved.base64,
        contentType: 'image/jpeg',
        width: saved.width,
        height: saved.height,
      });

      // Shows up in the terminal running `make mobile`.
      console.log('Plate photo stored in IRIS:', JSON.stringify(documentReference, null, 2));
      const attachment = documentReference.content[0].attachment;
      setStatus({
        kind: 'done',
        message: `Saved ${attachment.url} (${Math.round(attachment.size / 1024)} KB)\nDocumentReference/${documentReference.id}`,
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      console.error('Plate photo upload failed:', message);
      setStatus({ kind: 'error', message });
    }
  }

  const busy = status.kind === 'busy';

  return (
    <View style={styles.container}>
      <Text style={styles.title}>stoptusinapp</Text>

      {previewUri ? (
        <Image source={{ uri: previewUri }} style={styles.preview} />
      ) : (
        <View style={[styles.preview, styles.placeholder]}>
          <Text style={styles.placeholderText}>No photo yet</Text>
        </View>
      )}

      <Pressable
        onPress={takePhoto}
        disabled={busy}
        style={({ pressed }) => [styles.button, (pressed || busy) && styles.buttonPressed]}
      >
        <Text style={styles.buttonText}>Take photo</Text>
      </Pressable>

      <View style={styles.statusRow}>
        {busy && <ActivityIndicator />}
        {status.kind !== 'idle' && (
          <Text style={[styles.status, status.kind === 'error' && styles.error]}>{status.message}</Text>
        )}
      </View>

      <StatusBar style="auto" />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#fff',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 16,
    padding: 24,
  },
  title: {
    fontSize: 28,
    fontWeight: '700',
  },
  preview: {
    width: '100%',
    aspectRatio: 4 / 3,
    borderRadius: 12,
    backgroundColor: '#f2f2f2',
  },
  placeholder: {
    alignItems: 'center',
    justifyContent: 'center',
  },
  placeholderText: {
    color: '#888',
  },
  button: {
    backgroundColor: '#1f6feb',
    paddingVertical: 14,
    paddingHorizontal: 32,
    borderRadius: 999,
  },
  buttonPressed: {
    opacity: 0.6,
  },
  buttonText: {
    color: '#fff',
    fontSize: 17,
    fontWeight: '600',
  },
  statusRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    minHeight: 40,
  },
  status: {
    textAlign: 'center',
    color: '#333',
  },
  error: {
    color: '#c62828',
  },
});
