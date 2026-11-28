import * as Haptics from 'expo-haptics';
import { useMemo, useRef, useState } from 'react';
import { View } from 'react-native';
import { Gesture, GestureDetector } from 'react-native-gesture-handler';

// Slider for the eaten amount whose step depends on how fast the finger moves: at normal speed the
// thumb stays under the finger, a slow drag goes gram by gram. HeroUI's Slider maps the finger position
// straight to the value, which cannot do both, so this one is drawn here.
const THUMB = 28;
const FINE_PX = 3; // slow drag: this many px of travel per 1 unit
const SLOW = 40; // px/s, at or under this the drag is fully fine
const FAST = 260; // px/s, at or over this the thumb follows the finger 1:1

type Props = { value: number; max: number; onChange: (value: number) => void; label: string };

export function AmountSlider({ value, max, onChange, label }: Props) {
  const [width, setWidth] = useState(0);
  const exact = useRef(value); // fractional value while dragging
  const shown = useRef(Math.round(value));
  const lastTick = useRef(0);
  // the gesture is built once; it reads the latest props through this ref
  const live = useRef({ value, max, width, onChange });
  live.current = { value, max, width, onChange };

  const pan = useMemo(
    () =>
      Gesture.Pan()
        .runOnJS(true)
        .activeOffsetX([-6, 6]) // a sideways drag; vertical movement stays with the page scroll
        .failOffsetY([-12, 12])
        .onStart(() => {
          exact.current = live.current.value;
          shown.current = Math.round(live.current.value);
        })
        .onChange((e) => {
          const { max: top, width: w, onChange: emit } = live.current;
          if (!w) return;
          const t = Math.min(1, Math.max(0, (Math.abs(e.velocityX) - SLOW) / (FAST - SLOW)));
          const direct = top / Math.max(1, w - THUMB); // thumb keeps up with the finger
          const fine = Math.min(direct, 1 / FINE_PX);
          const perPx = fine + t * (direct - fine);
          exact.current = Math.min(top, Math.max(0, exact.current + e.changeX * perPx));
          const next = Math.round(exact.current);
          if (next === shown.current) return;
          shown.current = next;
          const end = next <= 0 || next >= top;
          const now = Date.now();
          if (end || now - lastTick.current > 45) {
            lastTick.current = now;
            (end ? Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium) : Haptics.selectionAsync()).catch(() => undefined);
          }
          emit(next);
        }),
    [],
  );

  const fraction = max > 0 ? Math.min(1, Math.max(0, value / max)) : 0;
  const travel = Math.max(0, width - THUMB);

  return (
    <GestureDetector gesture={pan}>
      <View
        className="justify-center py-2"
        onLayout={(e) => setWidth(e.nativeEvent.layout.width)}
        accessible
        accessibilityRole="adjustable"
        accessibilityLabel={label}
        accessibilityValue={{ min: 0, max: Math.round(max), now: Math.round(value) }}
        accessibilityActions={[{ name: 'increment' }, { name: 'decrement' }]}
        onAccessibilityAction={(e) => onChange(Math.min(max, Math.max(0, Math.round(value) + (e.nativeEvent.actionName === 'increment' ? 1 : -1))))}
      >
        <View className="h-5 overflow-hidden rounded-full bg-surface-secondary">
          <View className="h-5 rounded-full bg-accent" style={{ width: travel * fraction + THUMB }} />
        </View>
        <View
          className="absolute rounded-full border-2 border-accent bg-white"
          style={{ left: travel * fraction + 2, width: THUMB - 4, height: 16 }}
        />
      </View>
    </GestureDetector>
  );
}
