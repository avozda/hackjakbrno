import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import * as ImagePicker from 'expo-image-picker';

import type { PlatePhoto } from './fhir';

// Long edge of the uploaded image. Enough for a plate, keeps uploads to a few hundred KB.
const MAX_EDGE = 1280;

export type CapturedPhoto = PlatePhoto & { previewUri: string };

// Opens the camera; resolves to null if the user cancels.
export async function capturePlatePhoto(): Promise<CapturedPhoto | null> {
  const permission = await ImagePicker.requestCameraPermissionsAsync();
  if (!permission.granted) throw new Error('Camera permission denied');

  const result = await ImagePicker.launchCameraAsync({ mediaTypes: ['images'], quality: 1 });
  if (result.canceled) return null;
  const asset = result.assets[0];

  const landscape = asset.width >= asset.height;
  const image = await ImageManipulator.manipulate(asset.uri)
    .resize(landscape ? { width: Math.min(MAX_EDGE, asset.width) } : { height: Math.min(MAX_EDGE, asset.height) })
    .renderAsync();
  const saved = await image.saveAsync({ format: SaveFormat.JPEG, compress: 0.7, base64: true });
  if (!saved.base64) throw new Error('Image manipulator returned no Base64 data');

  return {
    base64: saved.base64,
    contentType: 'image/jpeg',
    width: saved.width,
    height: saved.height,
    previewUri: asset.uri,
  };
}
