import { Spinner, Typography, useThemeColor } from 'heroui-native';
import { useEffect, useMemo, useRef } from 'react';
import { View } from 'react-native';
import Animated, {
  cancelAnimation,
  Easing,
  FadeIn,
  useAnimatedProps,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withSequence,
  withSpring,
  withTiming,
} from 'react-native-reanimated';
import Svg, { Circle, G, SvgXml } from 'react-native-svg';

import { MASCOT_LIGHT, PLATE, dotSvg, mascotLayers, type MascotColors, type MascotMood } from './mascotSvg';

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
  const mounted = useRef(false);

  useEffect(() => {
    const changed = mounted.current; // the mood changed while on screen (not a fresh mount)
    mounted.current = true;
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
        // one little jump for joy, then still
        scale.value = withSequence(withTiming(1.06, { duration: 200 }), withSpring(1, { damping: 13, stiffness: 300 }));
        y.value = withSequence(withTiming(-lift * 4, { duration: 200, easing: Easing.out(Easing.quad) }), withSpring(0, { damping: 12, stiffness: 300 }));
        break;
      case 'worried':
        // a sigh, only when the mood turns worried on screen: re-showing a screen (tab switch) stays calm
        if (changed) {
          scale.value = withSequence(withTiming(1.02, { duration: 300, easing: SMOOTH }), withTiming(1, { duration: 300, easing: SMOOTH }));
          y.value = withSequence(withTiming(-lift, { duration: 300, easing: SMOOTH }), withTiming(0, { duration: 300, easing: SMOOTH }));
        } else scale.value = withSpring(1, SETTLE);
        break;
      case 'thinking':
        // the rim spins (see Rim); the body only leans a little around its feet
        scale.value = withSpring(1, SETTLE);
        if (loop) turn.value = sway(3, 1400);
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

type Props = {
  mood?: MascotMood;
  size?: number;
  fraction?: number; // eaten part of the portion (0-1) shown on the rim; default: the mood's own
  animated?: boolean;
};

const AnimatedCircle = Animated.createAnimatedComponent(Circle);
const FILL_MS = 700;

// The coloured rim between the two static layers. A real fraction fills up once (0.7 s); the
// waiting mood's arc spins around the plate. Both run on the UI thread (no re-render, no SVG
// re-parse per frame) and stay still with reduced motion.
function Rim({ size, fraction, color, spin, animated }: { size: number; fraction: number; color: string; spin: boolean; animated: boolean }) {
  const reduced = useReducedMotion();
  const move = animated && !reduced;
  const shown = useSharedValue(move ? 0 : fraction);
  const turn = useSharedValue(0);
  useEffect(() => {
    shown.value = move ? withTiming(fraction, { duration: FILL_MS, easing: Easing.out(Easing.cubic) }) : fraction;
  }, [fraction, move, shown]);
  useEffect(() => {
    if (!spin || !move) return;
    turn.value = withRepeat(withTiming(360, { duration: 1100, easing: Easing.linear }), -1);
    return () => {
      cancelAnimation(turn);
      turn.value = 0;
    };
  }, [spin, move, turn]);
  const props = useAnimatedProps(() => ({
    strokeDashoffset: PLATE.circ * (1 - Math.min(shown.value, 1)),
    strokeOpacity: shown.value > 0.005 ? 1 : 0,
  }));
  const k = size / 280; // viewBox → px
  const style = useAnimatedStyle(() => ({ transform: [{ rotate: `${turn.value}deg` }] }));
  return (
    <Animated.View style={[{ position: 'absolute', width: size, height: size, transformOrigin: [PLATE.cx * k, PLATE.cy * k, 0] }, style]}>
      <Svg width={size} height={size} viewBox="0 0 280 280">
        <G rotation={-90} origin={`${PLATE.cx}, ${PLATE.cy}`}>
          <AnimatedCircle
            cx={PLATE.cx}
            cy={PLATE.cy}
            r={PLATE.r}
            fill="none"
            stroke={color}
            strokeWidth={PLATE.width}
            strokeLinecap="round"
            strokeDasharray={`${PLATE.circ} ${PLATE.circ}`}
            animatedProps={props}
          />
        </G>
      </Svg>
    </Animated.View>
  );
}

export function Mascot({ mood = 'default', size = 160, fraction, animated = true }: Props) {
  const colors = useMascotColors();
  const layers = useMemo(() => mascotLayers(mood, colors), [mood, colors]);
  const motion = useMascotMotion(mood, size, animated);
  return (
    // rotate around the feet, so it sways instead of spinning
    <Animated.View style={[{ width: size, height: size, transformOrigin: 'center bottom' }, motion]} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      <SvgXml xml={layers.back} width={size} height={size} style={{ position: 'absolute' }} />
      <Rim
        size={size}
        fraction={fraction ?? layers.ring.fraction}
        color={layers.ring.color}
        spin={mood === 'thinking' && fraction === undefined && size >= LOOP_FROM}
        animated={animated && (fraction !== undefined || mood === 'thinking')}
      />
      <SvgXml xml={layers.front} width={size} height={size} style={{ position: 'absolute' }} />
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

// Whole-screen or in-page loading: the thinking mascot, its rim spinning. Shows up only after
// 0.6 s, so a quick answer doesn't flash it. With reduced motion nothing spins, so a small
// spinner says that something is still happening.
export function MascotLoading({ fill = true }: { fill?: boolean }) {
  const reduced = useReducedMotion();
  return (
    <View className={`items-center justify-center ${fill ? 'flex-1 bg-background' : 'py-8'}`}>
      <Animated.View entering={reduced ? undefined : FadeIn.delay(600).duration(180)} style={{ alignItems: 'center', gap: 8 }}>
        <Mascot mood="thinking" size={120} />
        {reduced && <Spinner size="sm" />}
      </Animated.View>
    </View>
  );
}

// The dot of the wordmark: just the plate with a face, readable from 12 px up. Static.
export function MascotDot({ size = 12 }: { size?: number }) {
  const colors = useMascotColors();
  const xml = useMemo(() => dotSvg(colors), [colors]);
  return <SvgXml xml={xml} width={size} height={size} accessibilityElementsHidden importantForAccessibility="no" />;
}
