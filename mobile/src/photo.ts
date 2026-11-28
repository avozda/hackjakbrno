import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import * as ImagePicker from 'expo-image-picker';

import type { PhotoFile } from './api';

// Long edge of the uploaded image. Enough for a plate, keeps uploads to a few hundred KB.
const MAX_EDGE = 1280;

export type CapturedPhoto = PhotoFile & { width: number; height: number; previewUri: string };

// 'camera' takes a new photo; 'library' picks an existing image (gallery, Files, Drive) - handy
// for testing with the FNUSA kitchen photos instead of photographing a screen.
export type PhotoSource = 'camera' | 'library';

// Resolves to null if the user cancels.
export async function capturePlatePhoto(source: PhotoSource = 'camera'): Promise<CapturedPhoto | null> {
  let result: ImagePicker.ImagePickerResult;
  if (source === 'camera') {
    const permission = await ImagePicker.requestCameraPermissionsAsync();
    if (!permission.granted) throw new Error('Camera permission denied');
    result = await ImagePicker.launchCameraAsync({ mediaTypes: ['images'], quality: 1 });
  } else {
    // The system photo picker needs no media-library permission.
    result = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 1 });
  }
  if (result.canceled) return null;
  const asset = result.assets[0];

  const landscape = asset.width >= asset.height;
  const image = await ImageManipulator.manipulate(asset.uri)
    .resize(landscape ? { width: Math.min(MAX_EDGE, asset.width) } : { height: Math.min(MAX_EDGE, asset.height) })
    .renderAsync();
  const saved = await image.saveAsync({ format: SaveFormat.JPEG, compress: 0.7 });

  return {
    uri: saved.uri,
    width: saved.width,
    height: saved.height,
    previewUri: asset.uri,
  };
}
