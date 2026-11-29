import { useEffect, useRef, useState, type ReactNode } from 'react';
import { StyleSheet, type StyleProp, type ViewStyle } from 'react-native';
import Animated, {
  Easing,
  FadeIn,
  FadeInLeft,
  FadeInRight,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withTiming,
} from 'react-native-reanimated';

// Screens are switched with state, so nothing animates by itself. ScreenMotion gives each screen a
// short entrance: deeper screens slide in from the right, going back slides in from the left, same
// depth just fades. Only the new screen moves (no second copy of the old one stays mounted), and
// the system "Reduce motion" setting turns it off (Reanimated's default).

const DURATION = 240;
const EASE = Easing.out(Easing.cubic);

type Props = { id: string; depth: number; children: ReactNode };

export function ScreenMotion({ id, depth, children }: Props) {
  const last = useRef<{ id: string; depth: number } | null>(null);
  const prev = last.current;
  if (!prev || prev.id !== id) last.current = { id, depth };
  const entering = !prev
    ? undefined // first screen after launch: no animation
    : depth > prev.depth
      ? FadeInRight.duration(DURATION).easing(EASE)
      : depth < prev.depth
        ? FadeInLeft.duration(DURATION).easing(EASE)
        : FadeIn.duration(DURATION).easing(EASE);
  return (
    <Animated.View key={id} entering={entering} style={styles.fill}>
      {children}
    </Animated.View>
  );
}

// A quick crossfade for content that swaps in place (tabs).
export function FadeSwap({ id, children }: { id: string; children: ReactNode }) {
  const first = useRef(true);
  const entering = first.current ? undefined : FadeIn.duration(180);
  first.current = false;
  return (
    <Animated.View key={id} entering={entering} style={styles.fill}>
      {children}
    </Animated.View>
  );
}

// Chart bars and nutrient bars grow from their base the first time a set of numbers is shown in
// this app session (not after pull to refresh or a tab switch). Short, so reading isn't delayed:
// the numbers next to them are there from the first frame.
const grown = new Set<string>();

export function useGrowOnce(key: string): boolean {
  const reduced = useReducedMotion();
  const [play] = useState(() => !reduced && !grown.has(key));
  useEffect(() => {
    grown.add(key);
  }, [key]);
  return play;
}

type GrowProps = { play: boolean; axis: 'x' | 'y'; delay?: number; className?: string; style?: StyleProp<ViewStyle> };

export function Grow({ play, axis, delay = 0, className, style }: GrowProps) {
  const k = useSharedValue(play ? 0 : 1);
  useEffect(() => {
    if (play) k.value = withDelay(delay, withTiming(1, { duration: axis === 'y' ? 180 : 220, easing: Easing.out(Easing.cubic) }));
  }, [play, delay, axis, k]);
  const anim = useAnimatedStyle(() => ({ transform: axis === 'y' ? [{ scaleY: k.value }] : [{ scaleX: k.value }] }));
  return <Animated.View className={className} style={[style, { transformOrigin: axis === 'y' ? 'bottom' : 'left' }, anim]} />;
}

const styles = StyleSheet.create({ fill: { flex: 1 } });
