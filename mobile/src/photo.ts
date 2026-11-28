import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import { Alert } from 'react-native';
import * as ImagePicker from 'expo-image-picker';

import type { PhotoFile } from './api';
import { t } from './i18n';

// Long edge of the uploaded image. Enough for a plate, keeps uploads to a few hundred KB.
const MAX_EDGE = 1280;

export type CapturedPhoto = PhotoFile & { width: number; height: number; previewUri: string };

// 'camera' takes a new photo; 'library' picks an existing image (gallery, Files, Drive) - handy
// for testing with the FNUSA kitchen photos instead of photographing a screen.
export type PhotoSource = 'camera' | 'library';

export type CaptureOptions = {
  source?: PhotoSource;
  // Optional BEFORE tray photo URI shown as a translucent alignment ghost in the live camera.
  ghostUri?: string | null;
  title?: string;
  // Called as soon as a photo is chosen, before it is resized (resizing a full camera photo takes
  // a moment): the place to show "working" right away.
  onTaken?: () => void;
};

export type RawCameraAsset = { uri: string; width: number; height: number };
export type TrayCameraRequest = { ghostUri?: string | null; title?: string };

let cameraHandler: ((req: TrayCameraRequest) => Promise<RawCameraAsset | null>) | null = null;

export function registerTrayCameraHandler(handler: (req: TrayCameraRequest) => Promise<RawCameraAsset | null>): () => void {
  cameraHandler = handler;
  return () => {
    if (cameraHandler === handler) cameraHandler = null;
  };
}

// Testing only: in development (Expo Go, __DEV__) the photo buttons first ask whether to take a
// photo or pick a file. Production builds go straight to the camera.
function askSource(): Promise<PhotoSource | null> {
  if (!__DEV__) return Promise.resolve('camera');
  return new Promise((resolve) => {
    Alert.alert(
      t('camera.title'),
      undefined,
      [
        { text: t('camera.sourceCamera'), onPress: () => resolve('camera') },
        { text: t('camera.sourceFile'), onPress: () => resolve('library') },
        { text: t('common.cancel'), style: 'cancel', onPress: () => resolve(null) },
      ],
      { cancelable: true, onDismiss: () => resolve(null) },
    );
  });
}

// Resolves to null if the user cancels. Without `source`, asks first (development only).
export async function capturePlatePhoto(sourceOrOptions?: PhotoSource | CaptureOptions): Promise<CapturedPhoto | null> {
  const opts: CaptureOptions = typeof sourceOrOptions === 'string' ? { source: sourceOrOptions } : (sourceOrOptions ?? {});
  const source = opts.source ?? (await askSource()) ?? undefined;
  if (!source) return null;

  let asset: RawCameraAsset | null = null;
  if (source === 'camera' && cameraHandler) {
    asset = await cameraHandler({ ghostUri: opts.ghostUri, title: opts.title });
  } else {
    let result: ImagePicker.ImagePickerResult;
    if (source === 'camera') {
      const permission = await ImagePicker.requestCameraPermissionsAsync();
      if (!permission.granted) throw new Error('Camera permission denied');
      result = await ImagePicker.launchCameraAsync({ mediaTypes: ['images'], quality: 1 });
    } else {
      // The system photo picker needs no media-library permission.
      result = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 1 });
    }
    if (!result.canceled) {
      const picked = result.assets[0];
      asset = { uri: picked.uri, width: picked.width, height: picked.height };
    }
  }
  if (!asset) return null;
  opts.onTaken?.();

  const landscape = asset.width >= asset.height;
  const image = await ImageManipulator.manipulate(asset.uri)
    .resize(landscape ? { width: Math.min(MAX_EDGE, asset.width) } : { height: Math.min(MAX_EDGE, asset.height) })
    .renderAsync();
  const saved = await image.saveAsync({ format: SaveFormat.JPEG, compress: 0.88 });

  return {
    uri: saved.uri,
    width: saved.width,
    height: saved.height,
    previewUri: asset.uri,
  };
}
