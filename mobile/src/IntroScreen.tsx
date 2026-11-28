import { Button, Typography } from 'heroui-native';
import { useState } from 'react';
import { View } from 'react-native';

import { Page, TopBar } from './layout';
import { Mascot } from './Mascot';
import type { MascotMood } from './mascotSvg';

// Very first launch, before the role choice: what the app does, one short step per screen.
// The mascot is decorative, so the heading and sentence carry the meaning.
const STEPS: { mood: MascotMood; title: string; text: string }[] = [
  { mood: 'default', title: 'Vítejte v aplikaci porce.', text: 'Pomáhá v nemocnici sledovat, kolik toho sníte.' },
  { mood: 'photo', title: 'Vyfoťte podnos před jídlem', text: 'Celý podnos shora, i s papírovým štítkem.' },
  { mood: 'thinking', title: 'Po jídle vyfoťte podnos znovu', text: 'Aplikace z fotek odhadne, kolik jste snědli.' },
  { mood: 'happy', title: 'Sestra odhad zkontroluje', text: 'Potvrdí ho a uvidí, kolik toho za den sníte.' },
];

export function IntroScreen({ onDone, initialStep = 0 }: { onDone: () => void; initialStep?: number }) {
  const [step, setStep] = useState(initialStep);
  const { mood, title, text } = STEPS[step];
  const last = step === STEPS.length - 1;

  return (
    <View className="flex-1 bg-background">
      <TopBar
        right={
          !last && (
            <Button variant="ghost" size="sm" onPress={onDone}>
              <Button.Label>Přeskočit</Button.Label>
            </Button>
          )
        }
      />
      <Page
        footer={
          <Button size="lg" onPress={() => (last ? onDone() : setStep(step + 1))}>
            <Button.Label>{last ? 'Začít' : 'Další'}</Button.Label>
          </Button>
        }
      >
        <View className="items-center pt-4">
          <Mascot mood={mood} size={168} />
        </View>
        <Typography.Heading type="h3" align="center">
          {title}
        </Typography.Heading>
        <Typography align="center">{text}</Typography>
        <View
          className="flex-row justify-center gap-2 pt-2"
          accessible
          accessibilityLabel={`Krok ${step + 1} ze ${STEPS.length}`}
        >
          {STEPS.map((s, i) => (
            <View key={s.mood} className={`size-2 rounded-full ${i === step ? 'bg-accent' : 'bg-surface-secondary'}`} />
          ))}
        </View>
      </Page>
    </View>
  );
}
