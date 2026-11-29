import { Button, Typography } from 'heroui-native';
import { Modal, Pressable, useWindowDimensions, View } from 'react-native';
import Animated, { FadeIn } from 'react-native-reanimated';

// A one-time tip over the screen: everything dims except the thing it talks about (a cut-out around
// `target`, in window coordinates), with a short text and one button. Used for first-time hints.
export type Rect = { x: number; y: number; width: number; height: number };

type Props = { target: Rect | null; title: string; text: string; button: string; onDone: () => void };

const PAD = 6;
const RADIUS = 28; // of the cut-out: the card's own corner plus PAD, so the two curves run parallel
const FRAME = 2000; // width of the dim frame around the cut-out: more than any screen
const DIM = 'rgba(0,0,0,0.62)';

export function CoachMark({ target, title, text, button, onDone }: Props) {
  const { width, height } = useWindowDimensions();
  if (!target) return null;
  const top = Math.max(0, target.y - PAD);
  const bottom = Math.min(height, target.y + target.height + PAD);
  const left = Math.max(0, target.x - PAD);
  const right = Math.min(width, target.x + target.width + PAD);
  // the card goes below the cut-out, or above it when there's no room
  const below = height - bottom > 220;
  return (
    <Modal visible transparent animationType="none" onRequestClose={onDone} statusBarTranslucent>
      <Animated.View entering={FadeIn.duration(220)} style={{ flex: 1 }}>
        <Pressable style={{ flex: 1 }} onPress={onDone} accessibilityLabel={button}>
          {/* One view whose very thick border is the dimming: its transparent middle is the cut-out,
              so the hole gets rounded corners (four rectangles around it could only make a box). */}
          <View
            pointerEvents="none"
            style={{
              position: 'absolute',
              left: left - FRAME,
              top: top - FRAME,
              width: right - left + 2 * FRAME,
              height: bottom - top + 2 * FRAME,
              borderWidth: FRAME,
              borderColor: DIM,
              borderRadius: RADIUS + FRAME,
            }}
          />
          <View
            className="border-2 border-accent"
            style={{ position: 'absolute', left, top, width: right - left, height: bottom - top, borderRadius: RADIUS }}
          />
        </Pressable>
        <View className="absolute left-4 right-4 gap-3 rounded-2xl bg-surface p-4" style={below ? { top: bottom + 12 } : { bottom: height - top + 12 }}>
          <Typography weight="bold">{title}</Typography>
          <Typography color="muted">{text}</Typography>
          <Button onPress={onDone}>{button}</Button>
        </View>
      </Animated.View>
    </Modal>
  );
}
