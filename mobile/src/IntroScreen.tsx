import { Button, Typography } from 'heroui-native';
import { useRef, useState } from 'react';
import { useWindowDimensions, View } from 'react-native';
import Animated, {
  Extrapolation,
  interpolate,
  runOnJS,
  useAnimatedRef,
  useAnimatedScrollHandler,
  useAnimatedStyle,
  useSharedValue,
  type SharedValue,
} from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { t, type StringKey } from './i18n';
import { TopBar } from './layout';
import { Mascot } from './Mascot';
import type { MascotMood } from './mascotSvg';

// Very first launch, before the role choice: what the app does, one short step per screen.
// The mascot is decorative, so the heading and sentence carry the meaning.
const STEPS: { mood: MascotMood; title: StringKey; text: StringKey }[] = [
  { mood: 'default', title: 'intro.s1.title', text: 'intro.s1.text' },
  { mood: 'photo', title: 'intro.s2.title', text: 'intro.s2.text' },
  { mood: 'thinking', title: 'intro.s3.title', text: 'intro.s3.text' },
  { mood: 'happy', title: 'intro.s4.title', text: 'intro.s4.text' },
];

export function IntroScreen({ onDone, initialStep = 0 }: { onDone: () => void; initialStep?: number }) {
  const [step, setStep] = useState(initialStep);
  const { width } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const pager = useAnimatedRef<Animated.ScrollView>();
  const last = step === STEPS.length - 1;
  // Pages scrolled, as a fraction (1.5 = halfway between the second and third step). The dots and
  // the page contents follow it frame by frame, so everything moves with the finger.
  const progress = useSharedValue(initialStep);
  const shown = useRef(initialStep);

  function settle(i: number) {
    if (shown.current === i) return;
    shown.current = i;
    setStep(i);
  }

  const onScroll = useAnimatedScrollHandler((e) => {
    progress.value = e.contentOffset.x / width;
    const nearest = Math.min(STEPS.length - 1, Math.max(0, Math.round(progress.value)));
    runOnJS(settle)(nearest); // the button label flips halfway through the swipe
  });

  // Swiping and the button move the same pager.
  function goTo(i: number) {
    pager.current?.scrollTo({ x: i * width, animated: true });
  }

  return (
    <View className="flex-1 bg-background">
      <TopBar
        right={
          !last && (
            <Button variant="ghost" size="sm" onPress={onDone}>
              <Button.Label>{t('intro.skip')}</Button.Label>
            </Button>
          )
        }
      />
      <Animated.ScrollView
        ref={pager}
        horizontal
        pagingEnabled
        showsHorizontalScrollIndicator={false}
        contentOffset={{ x: initialStep * width, y: 0 }}
        onScroll={onScroll}
        scrollEventThrottle={16}
        className="flex-1"
      >
        {STEPS.map((s, i) => (
          <Page key={s.mood} index={i} progress={progress} width={width}>
            {/* animated only on the visible step, so the entrance plays when it comes into view */}
            <Mascot mood={s.mood} size={168} animated={i === step} />
            <Typography.Heading type="h3" align="center">
              {t(s.title)}
            </Typography.Heading>
            <Typography align="center">{t(s.text)}</Typography>
          </Page>
        ))}
      </Animated.ScrollView>
      <View className="gap-4 px-4 pt-3" style={{ paddingBottom: insets.bottom + 12 }}>
        <View className="flex-row justify-center gap-2" accessible accessibilityLabel={t('intro.stepA11y', { n: step + 1, total: STEPS.length })}>
          {STEPS.map((s, i) => (
            <Dot key={s.mood} index={i} progress={progress} />
          ))}
        </View>
        <Button size="lg" onPress={() => (last ? onDone() : goTo(step + 1))}>
          <Button.Label>{last ? t('intro.start') : t('intro.next')}</Button.Label>
        </Button>
      </View>
    </View>
  );
}

// A step's page: fades and shrinks a little as it slides away, so the neighbour's text doesn't
// show at full strength beside the current one.
function Page({ index, progress, width, children }: { index: number; progress: SharedValue<number>; width: number; children: React.ReactNode }) {
  const style = useAnimatedStyle(() => {
    const d = Math.abs(progress.value - index);
    return {
      opacity: interpolate(d, [0, 0.6, 1], [1, 0.15, 0], Extrapolation.CLAMP),
      transform: [{ scale: interpolate(d, [0, 1], [1, 0.92], Extrapolation.CLAMP) }],
    };
  });
  return (
    <Animated.View style={[{ width }, style]} className="items-center justify-center gap-3 px-6">
      {children}
    </Animated.View>
  );
}

// Pager dot: grows into the accent pill as its page comes in, in step with the swipe.
const DOT = 8;
const PILL = 20;

function Dot({ index, progress }: { index: number; progress: SharedValue<number> }) {
  const near = (p: number) => {
    'worklet';
    return interpolate(Math.abs(p - index), [0, 1], [1, 0], Extrapolation.CLAMP);
  };
  const size = useAnimatedStyle(() => ({ width: DOT + (PILL - DOT) * near(progress.value) }));
  const fill = useAnimatedStyle(() => ({ opacity: near(progress.value) }));
  return (
    <Animated.View style={size} className="h-2 overflow-hidden rounded-full bg-surface-secondary">
      <Animated.View style={fill} className="absolute inset-0 rounded-full bg-accent" />
    </Animated.View>
  );
}
