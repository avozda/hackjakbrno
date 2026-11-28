import { CameraView, useCameraPermissions, type BarcodeScanningResult } from 'expo-camera';
import * as Haptics from 'expo-haptics';
import { Button, Card, Spinner, Typography } from 'heroui-native';
import { useEffect, useRef, useState } from 'react';
import { Image, Linking, useWindowDimensions, View } from 'react-native';
import Animated, { Easing, useAnimatedStyle, useReducedMotion, useSharedValue, withSequence, withTiming } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { t } from './i18n';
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
  // Patient pairing: the scan card also shows where the wristband is and what it's for.
  intro?: { text: string; image: number; imageLabel: string };
};

// Wristband QR scanner: resolves the code to a FHIR Patient (created on first scan).
export function ScanScreen({ title, hint, onPatient, onCancel, exit, intro }: Props) {
  const [permission, requestPermission] = useCameraPermissions();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState(false); // a short beat of feedback before moving on
  const reduced = useReducedMotion();
  const pulse = useSharedValue(0);
  const frameStyle = useAnimatedStyle(() => ({ transform: [{ scale: 1 + 0.04 * pulse.value }] }));
  const foundStyle = useAnimatedStyle(() => ({ opacity: pulse.value > 0 ? 1 : 0 }));
  const insets = useSafeAreaInsets();
  const { width, height } = useWindowDimensions();
  // The card must leave the scan frame free: smaller picture on small phones, frame shrinks too.
  const pictureWidth = Math.round(Math.min(140, width * 0.3));
  const frame = Math.round(Math.min(224, width * 0.6, height * 0.28));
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
      setError(t('scan.notWristband'));
      return;
    }
    handling.current = true;
    setBusy(true);
    setError(null);
    try {
      const patient = await resolvePatient(code);
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => undefined);
      setFound(true);
      if (!reduced) {
        pulse.value = withSequence(withTiming(1, { duration: 140, easing: Easing.out(Easing.quad) }), withTiming(0.6, { duration: 220 }));
        await new Promise((resolve) => setTimeout(resolve, 360));
      }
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
          {t('common.back')}
        </Button>
      )}
      {exit && (
        <Button variant="ghost" onPress={exit.onPress}>
          {exit.label}
        </Button>
      )}
    </>
  );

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
          <Typography color="muted">{t('scan.needCamera')}</Typography>
          {permission.canAskAgain ? (
            <Button onPress={requestPermission}>{t('common.allowCamera')}</Button>
          ) : (
            <Button onPress={() => Linking.openSettings()}>{t('common.openSettings')}</Button>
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
        <Animated.View style={[{ width: frame, height: frame }, frameStyle]}>
          <View className="absolute inset-0 rounded-3xl border-2 border-white" />
          <Animated.View className="absolute inset-0 rounded-3xl border-4 border-accent" style={foundStyle} />
        </Animated.View>
      </View>
      <View className="w-full max-w-xl self-center px-4" style={{ paddingBottom: insets.bottom + 16 }}>
        <Card>
          <Card.Body className="gap-3">
            <View className="flex-row items-center gap-3">
              <Mascot mood={found ? 'happy' : busy ? 'thinking' : 'photo'} size={56} />
              <View className="flex-1 gap-1">
                <Card.Title>{title}</Card.Title>
                {hint && <Card.Description>{hint}</Card.Description>}
              </View>
            </View>
            {intro && !busy && (
              <View className="flex-row items-center gap-3">
                <Image
                  source={intro.image}
                  accessible
                  accessibilityLabel={intro.imageLabel}
                  resizeMode="cover"
                  style={{ width: pictureWidth, height: Math.round(pictureWidth * 0.75), borderRadius: 16 }}
                />
                <Typography type="body-sm" color="muted" className="flex-1">
                  {intro.text}
                </Typography>
              </View>
            )}
            {busy && reduced && <Spinner />}
            {error && <Notice status="danger">{error}</Notice>}
          </Card.Body>
          {(onCancel || exit) && <Card.Footer className="flex-row gap-2">{exits}</Card.Footer>}
        </Card>
      </View>
    </View>
  );
}
