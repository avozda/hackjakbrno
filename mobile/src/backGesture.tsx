import * as Haptics from 'expo-haptics';
import { useEffect, useMemo, useRef, type ReactNode } from 'react';
import { BackHandler, Platform, StyleSheet, View } from 'react-native';
import { Gesture, GestureDetector, GestureHandlerRootView } from 'react-native-gesture-handler';

// The app switches screens with state, not a native stack, so iOS's swipe from the left edge and
// Android's back (button or the system edge swipe) do nothing by themselves. Every TopBar with a
// back arrow registers it here; the gesture runs the newest one, like tapping the arrow. Android's
// system back gesture arrives as hardwareBackPress, so the edge pan is only needed on iOS.

type Handler = { current: () => void };
const handlers: Handler[] = [];

export function runBack(): boolean {
  const top = handlers[handlers.length - 1];
  if (!top) return false;
  Haptics.selectionAsync().catch(() => undefined);
  top.current();
  return true;
}

export function useBackGesture(onBack: (() => void) | undefined) {
  const ref = useRef(onBack ?? (() => undefined));
  ref.current = onBack ?? (() => undefined);
  const active = !!onBack;
  useEffect(() => {
    if (!active) return;
    const entry: Handler = { current: () => ref.current() };
    handlers.push(entry);
    return () => {
      const i = handlers.lastIndexOf(entry);
      if (i >= 0) handlers.splice(i, 1);
    };
  }, [active]);
}

const EDGE = 28; // px from the left edge where the swipe has to start
const DISTANCE = 70; // px to the right, or a quick flick
const FLICK = 600; // px/s

// Wraps a screen tree. `root`: also its own gesture root (needed inside a native Modal).
export function EdgeSwipeBack({ children, root = false }: { children: ReactNode; root?: boolean }) {
  const swipe = useMemo(
    () =>
      Gesture.Pan()
        .runOnJS(true)
        .hitSlop({ left: 0, width: EDGE })
        .activeOffsetX(15)
        .failOffsetY([-25, 25])
        .onEnd((e) => {
          if (e.translationX > DISTANCE || e.velocityX > FLICK) runBack();
        }),
    [],
  );

  useEffect(() => {
    if (root) return; // the Modal's onRequestClose handles Android back there
    const sub = BackHandler.addEventListener('hardwareBackPress', runBack);
    return () => sub.remove();
  }, [root]);

  const body =
    Platform.OS === 'ios' ? (
      <GestureDetector gesture={swipe}>
        <View style={styles.fill} collapsable={false}>
          {children}
        </View>
      </GestureDetector>
    ) : (
      children
    );
  return root ? <GestureHandlerRootView style={styles.fill}>{body}</GestureHandlerRootView> : <>{body}</>;
}

const styles = StyleSheet.create({ fill: { flex: 1 } });
