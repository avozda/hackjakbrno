import { Button, Typography } from 'heroui-native';
import { useRef, useState } from 'react';
import { ScrollView, useWindowDimensions, View } from 'react-native';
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
  const pager = useRef<React.ComponentRef<typeof ScrollView>>(null);
  const last = step === STEPS.length - 1;

  // Swiping and the button move the same pager; the dots follow it.
  function goTo(i: number) {
    pager.current?.scrollTo({ x: i * width, animated: true });
    setStep(i);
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
      <ScrollView
        ref={pager}
        horizontal
        pagingEnabled
        showsHorizontalScrollIndicator={false}
        contentOffset={{ x: initialStep * width, y: 0 }}
        onMomentumScrollEnd={(e) => setStep(Math.round(e.nativeEvent.contentOffset.x / width))}
        className="flex-1"
      >
        {STEPS.map((s, i) => (
          <View key={s.mood} style={{ width }} className="items-center justify-center gap-3 px-6">
            {/* animated only on the visible step, so the entrance plays when it comes into view */}
            <Mascot mood={s.mood} size={168} animated={i === step} />
            <Typography.Heading type="h3" align="center">
              {t(s.title)}
            </Typography.Heading>
            <Typography align="center">{t(s.text)}</Typography>
          </View>
        ))}
      </ScrollView>
      <View className="gap-4 px-4 pt-3" style={{ paddingBottom: insets.bottom + 12 }}>
        <View className="flex-row justify-center gap-2" accessible accessibilityLabel={t('intro.stepA11y', { n: step + 1, total: STEPS.length })}>
          {STEPS.map((s, i) => (
            <View key={s.mood} className={`h-2 rounded-full ${i === step ? 'w-5 bg-accent' : 'w-2 bg-surface-secondary'}`} />
          ))}
        </View>
        <Button size="lg" onPress={() => (last ? onDone() : goTo(step + 1))}>
          <Button.Label>{last ? t('intro.start') : t('intro.next')}</Button.Label>
        </Button>
      </View>
    </View>
  );
}
