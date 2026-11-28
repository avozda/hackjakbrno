import { Spinner, Typography, useThemeColor } from 'heroui-native';
import { useEffect, useMemo, useState } from 'react';
import { View } from 'react-native';
import Animated, {
  cancelAnimation,
  Easing,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withRepeat,
  withSequence,
  withSpring,
  withTiming,
} from 'react-native-reanimated';
import { SvgXml } from 'react-native-svg';

import { MASCOT_LIGHT, dotSvg, mascotSvg, type MascotColors, type MascotMood } from './mascotSvg';

// Porcík, the porce. mascot: the white plate from the FNUSA tray, which is also the dot of the
// wordmark. Decorative, so hidden from screen readers; the text next to it carries the message.
// The shapes live in docs/maskot/make_maskot.py (preview: docs/maskot/nahled.html).

// Accent and warning follow the theme; plate, ink and tray slate are the mascot's own colours.
// The app is light-only (app.json); mascotSvg.ts also has MASCOT_DARK for when that changes.
function useMascotColors(): MascotColors {
  const red = useThemeColor('accent');
  const warn = useThemeColor('warning');
  return useMemo(() => ({ ...MASCOT_LIGHT, red, warn }), [red, warn]);
}

const SMOOTH = Easing.inOut(Easing.sin);
// Entrance spring: quick and nearly without overshoot, so the figure is at rest in about a third of a second.
const SETTLE = { damping: 20, stiffness: 320 };
// Only the waiting mood keeps moving (it stands in for a spinner), and only from this size up.
const LOOP_FROM = 56;

// Whole-figure motion per mood: a short entrance, then still. Only 'thinking' (loading) keeps swaying.
// Off with reduced motion.
function useMascotMotion(mood: MascotMood, size: number, animated: boolean) {
  const reduced = useReducedMotion();
  const y = useSharedValue(0);
  const turn = useSharedValue(0);
  const scale = useSharedValue(1);
  const opacity = useSharedValue(1);

  useEffect(() => {
    const values = [y, turn, scale, opacity];
    values.forEach((v) => cancelAnimation(v));
    y.value = 0;
    turn.value = 0;
    scale.value = 1;
    opacity.value = 1;
    if (!animated || reduced) return;

    const lift = Math.max(2, size * 0.035);
    const loop = mood === 'thinking' && size >= LOOP_FROM;
    const bob = (amount: number, ms: number) =>
      withRepeat(withSequence(withTiming(-amount, { duration: ms, easing: SMOOTH }), withTiming(0, { duration: ms, easing: SMOOTH })), -1);
    const sway = (deg: number, ms: number) =>
      withRepeat(withSequence(withTiming(-deg, { duration: ms, easing: SMOOTH }), withTiming(deg, { duration: ms, easing: SMOOTH })), -1, true);

    // entrance: fade and settle in
    opacity.value = 0;
    opacity.value = withTiming(1, { duration: 150 });
    scale.value = 0.9;

    switch (mood) {
      case 'happy':
        // a little jump for joy, then a light bounce
        scale.value = withSequence(withTiming(1.06, { duration: 200 }), withSpring(1, { damping: 13, stiffness: 300 }));
        y.value = withSequence(
          withTiming(-lift * 4, { duration: 200, easing: Easing.out(Easing.quad) }),
          withSpring(0, { damping: 12, stiffness: 300 }),
          ...(loop ? [withDelay(400, bob(lift, 700))] : []),
        );
        break;
      case 'worried':
        // a short shake, then a slow, heavy breath
        scale.value = withSpring(1, SETTLE);
        turn.value = withSequence(withTiming(-5, { duration: 70 }), withRepeat(withTiming(5, { duration: 140 }), 4, true), withTiming(0, { duration: 70 }));
        if (loop) y.value = withDelay(800, bob(lift * 0.6, 1800));
        break;
      case 'thinking':
        scale.value = withSpring(1, SETTLE);
        if (loop) turn.value = sway(4, 1100);
        break;
      case 'photo':
        scale.value = withSpring(1, SETTLE);
        if (loop) {
          turn.value = sway(3, 1300);
          y.value = bob(lift * 0.6, 1300);
        }
        break;
      default:
        scale.value = withSpring(1, SETTLE);
        if (loop) y.value = bob(lift, 1300);
    }
    return () => values.forEach((v) => cancelAnimation(v));
  }, [mood, size, animated, reduced, y, turn, scale, opacity]);

  return useAnimatedStyle(() => ({
    opacity: opacity.value,
    transform: [{ translateY: y.value }, { rotate: `${turn.value}deg` }, { scale: scale.value }],
  }));
}

// The rim fills up to the eaten fraction when it first shows (about 0.7 s); static with reduced motion.
function useFilledFraction(target: number | undefined, animated: boolean): number | undefined {
  const reduced = useReducedMotion();
  const [shown, setShown] = useState(target === undefined || !animated || reduced ? target : 0);
  useEffect(() => {
    if (target === undefined || !animated || reduced) {
      setShown(target);
      return;
    }
    let frame = 0;
    const start = Date.now();
    const step = () => {
      const t = Math.min((Date.now() - start) / 700, 1);
      setShown(target * (1 - Math.pow(1 - t, 3)));
      if (t < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [target, animated, reduced]);
  return shown;
}

type Props = {
  mood?: MascotMood;
  size?: number;
  fraction?: number; // eaten part of the portion (0-1) shown on the rim; default: the mood's own
  animated?: boolean;
};

export function Mascot({ mood = 'default', size = 160, fraction, animated = true }: Props) {
  const colors = useMascotColors();
  const rim = useFilledFraction(fraction, animated);
  const xml = useMemo(() => mascotSvg(mood, colors, rim), [mood, colors, rim]);
  const motion = useMascotMotion(mood, size, animated);
  return (
    // rotate around the feet, so it sways instead of spinning
    <Animated.View style={[{ width: size, height: size, transformOrigin: 'center bottom' }, motion]} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      <SvgXml xml={xml} width={size} height={size} />
    </Animated.View>
  );
}

// Empty list or chart: a small mascot above one muted line.
export function MascotEmpty({ text }: { text: string }) {
  return (
    <View className="items-center gap-1 py-4">
      <Mascot size={72} />
      <Typography color="muted" align="center">
        {text}
      </Typography>
    </View>
  );
}

// Whole-screen or in-page loading: the thinking mascot with a small spinner under it.
export function MascotLoading({ fill = true }: { fill?: boolean }) {
  return (
    <View className={`items-center justify-center gap-2 ${fill ? 'flex-1 bg-background' : 'py-8'}`}>
      <Mascot mood="thinking" size={120} />
      <Spinner size="sm" />
    </View>
  );
}

// The dot of the wordmark: just the plate with a face, readable from 12 px up. Static.
export function MascotDot({ size = 12 }: { size?: number }) {
  const colors = useMascotColors();
  const xml = useMemo(() => dotSvg(colors), [colors]);
  return <SvgXml xml={xml} width={size} height={size} accessibilityElementsHidden importantForAccessibility="no" />;
}
