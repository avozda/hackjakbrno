import { CameraView, useCameraPermissions } from 'expo-camera';
import * as Haptics from 'expo-haptics';
import { Button, Spinner, Typography } from 'heroui-native';
import { useEffect, useRef, useState } from 'react';
import { Image, Linking, Modal, Pressable, StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { t } from './i18n';
import { Icon } from './icons';
import { Page, TopBar } from './layout';
import { Mascot, MascotDot } from './Mascot';
import { PhotoGuide } from './PhotoGuide';
import { registerTrayCameraHandler, type RawCameraAsset, type TrayCameraRequest } from './photo';
import { loadPhotoGuideSeen, savePhotoGuideSeen } from './storage';
import { EdgeSwipeBack } from './backGesture';

// Full-screen in-app tray camera using expo-camera. Shows an overhead tray framing guide and,
// for AFTER photos, a semi-transparent ghost overlay of the BEFORE photo so the tray lines up
// cleanly from the same angle and distance.
export function TrayCameraHost() {
  const [request, setRequest] = useState<(TrayCameraRequest & { resolve: (asset: RawCameraAsset | null) => void }) | null>(null);

  useEffect(() => {
    return registerTrayCameraHandler(
      (req) =>
        new Promise((resolve) => {
          setRequest({ ...req, resolve });
        }),
    );
  }, []);

  function finish(asset: RawCameraAsset | null) {
    const current = request;
    setRequest(null);
    current?.resolve(asset);
  }

  return (
    <Modal visible={!!request} animationType="slide" presentationStyle="fullScreen" onRequestClose={() => finish(null)}>
      {request && (
        <EdgeSwipeBack root>
          <TrayCameraView request={request} onDone={finish} />
        </EdgeSwipeBack>
      )}
    </Modal>
  );
}

export function TrayCameraView({ request, onDone }: { request: TrayCameraRequest; onDone: (asset: RawCameraAsset | null) => void }) {
  const [permission, requestPermission] = useCameraPermissions();
  const [ready, setReady] = useState(false);
  const [taking, setTaking] = useState(false);
  const [showGhost, setShowGhost] = useState(false); // the overlay is opt-in: it hides the live picture
  const [error, setError] = useState<string | null>(null);
  const cameraRef = useRef<CameraView>(null);
  const insets = useSafeAreaInsets();
  // Before photos only: the guide covers the camera on the first one (the camera starts behind it).
  const [guide, setGuide] = useState(false);
  useEffect(() => {
    if (request.ghostUri) return;
    loadPhotoGuideSeen()
      .then((seen) => !seen && setGuide(true))
      .catch(() => undefined);
  }, [request.ghostUri]);

  function closeGuide() {
    setGuide(false);
    savePhotoGuideSeen().catch(() => undefined);
  }

  async function shoot() {
    if (!ready || taking || !cameraRef.current) return;
    setTaking(true);
    setError(null);
    try {
      Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => undefined);
      const pic = await cameraRef.current.takePictureAsync({ quality: 0.95 });
      onDone({ uri: pic.uri, width: pic.width, height: pic.height });
    } catch (e) {
      setError(e instanceof Error ? e.message : t('camera.shootError'));
      setTaking(false);
    }
  }

  if (!permission) return <View className="flex-1 bg-black" />;

  if (!permission.granted) {
    return (
      <View className="flex-1 bg-background">
        <TopBar onBack={() => onDone(null)} title={request.title ?? t('camera.title')} />
        <Page
          footer={
            <Button variant="ghost" onPress={() => onDone(null)}>
              {t('common.cancel')}
            </Button>
          }
        >
          <View className="items-center pt-2">
            <Mascot mood="photo" size={120} />
          </View>
          <Typography.Heading type="h3">{t('camera.allowTitle')}</Typography.Heading>
          <Typography color="muted">{t('camera.allowText')}</Typography>
          {permission.canAskAgain ? (
            <Button onPress={requestPermission}>{t('common.allowCamera')}</Button>
          ) : (
            <Button onPress={() => Linking.openSettings()}>{t('common.openSettings')}</Button>
          )}
        </Page>
      </View>
    );
  }

  const hasGhost = !!request.ghostUri;
  const hint = hasGhost && showGhost
    ? t('camera.hintGhost')
    : hasGhost
      ? t('camera.hintAfter')
      : t('camera.hintBefore');

  return (
    <View className="flex-1 bg-black">
      <CameraView
        ref={cameraRef}
        style={StyleSheet.absoluteFill}
        facing="back"
        mode="picture"
        onCameraReady={() => setReady(true)}
        onMountError={(e) => setError(e.message || t('camera.mountError'))}
      />

      {hasGhost && showGhost && (
        <Image
          source={{ uri: request.ghostUri! }}
          resizeMode="cover"
          pointerEvents="none"
          style={[StyleSheet.absoluteFill, { opacity: 0.28 }]}
        />
      )}

      {/* Overhead tray framing corners */}
      <View
        pointerEvents="none"
        // ends below the tip and above the shutter, so neither sits on the guide
        style={[StyleSheet.absoluteFill, { paddingTop: insets.top + 108, paddingBottom: insets.bottom + 118 }]}
        className="items-center justify-center px-6"
      >
        <View className="h-full w-full rounded-3xl border border-white/40">
          <Corner position="top-left" />
          <Corner position="top-right" />
          <Corner position="bottom-left" />
          <Corner position="bottom-right" />
        </View>
      </View>

      {/* Top instruction bar */}
      <View className="px-4" style={{ paddingTop: insets.top + 10 }}>
        <View className="flex-row items-center justify-between gap-2">
          <Button size="sm" variant="secondary" onPress={() => onDone(null)}>
            <Button.Label>{t('common.cancel')}</Button.Label>
          </Button>
          {hasGhost ? (
            <Button size="sm" variant="secondary" onPress={() => setShowGhost((v) => !v)}>
              <Button.Label>{showGhost ? t('camera.hideGhost') : t('camera.showGhost')}</Button.Label>
            </Button>
          ) : (
            <Button size="sm" variant="secondary" isIconOnly onPress={() => setGuide(true)} accessibilityLabel={t('common.howToPhoto')}>
              <Icon name="help" size={20} />
            </Button>
          )}
        </View>
        <View className="mt-3 flex-row items-center gap-2 self-center rounded-full bg-black/65 py-1 pl-1.5 pr-4">
          <MascotDot size={28} />
          <Typography type="body-sm" className="shrink text-white">
            {hint}
          </Typography>
        </View>
        {error && (
          <View className="mt-2 self-center rounded-xl bg-danger/90 px-3 py-1.5">
            <Typography type="body-sm" className="text-center text-white">
              {error}
            </Typography>
          </View>
        )}
      </View>

      {/* Bottom shutter bar */}
      <View className="mt-auto items-center justify-center pb-4 pt-6" style={{ paddingBottom: insets.bottom + 20 }}>
        <Pressable
          onPress={shoot}
          disabled={!ready || taking}
          accessibilityRole="button"
          accessibilityLabel={t('camera.shutter')}
          className="size-20 items-center justify-center rounded-full border-4 border-white bg-white/20"
        >
          {taking ? (
            <Spinner color="#ffffff" />
          ) : (
            <View className="size-14 items-center justify-center rounded-full bg-white">
              <Icon name="camera" size={24} tone="foreground" />
            </View>
          )}
        </Pressable>
      </View>

      {guide && (
        <View style={StyleSheet.absoluteFill}>
          <PhotoGuide onDone={closeGuide} onBack={() => onDone(null)} />
        </View>
      )}
    </View>
  );
}

function Corner({ position }: { position: 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right' }) {
  const pos =
    position === 'top-left'
      ? 'top-0 left-0 border-t-4 border-l-4 rounded-tl-3xl'
      : position === 'top-right'
        ? 'top-0 right-0 border-t-4 border-r-4 rounded-tr-3xl'
        : position === 'bottom-left'
          ? 'bottom-0 left-0 border-b-4 border-l-4 rounded-bl-3xl'
          : 'bottom-0 right-0 border-b-4 border-r-4 rounded-br-3xl';
  return <View className={`absolute size-8 border-white ${pos}`} />;
}
