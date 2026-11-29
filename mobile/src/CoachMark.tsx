import { Button, Typography } from 'heroui-native';
import { Modal, Pressable, useWindowDimensions, View } from 'react-native';
import Animated, { FadeIn } from 'react-native-reanimated';

// A one-time tip over the screen: everything dims except the thing it talks about (a cut-out around
// `target`, in window coordinates), with a short text and one button. Used for first-time hints.
export type Rect = { x: number; y: number; width: number; height: number };

type Props = { target: Rect | null; title: string; text: string; button: string; onDone: () => void };

const PAD = 6;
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
          <View style={{ position: 'absolute', left: 0, right: 0, top: 0, height: top, backgroundColor: DIM }} />
          <View style={{ position: 'absolute', left: 0, right: 0, top: bottom, bottom: 0, backgroundColor: DIM }} />
          <View style={{ position: 'absolute', left: 0, width: left, top, height: bottom - top, backgroundColor: DIM }} />
          <View style={{ position: 'absolute', left: right, right: 0, top, height: bottom - top, backgroundColor: DIM }} />
          <View
            className="rounded-2xl border-2 border-accent"
            style={{ position: 'absolute', left, top, width: right - left, height: bottom - top }}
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
