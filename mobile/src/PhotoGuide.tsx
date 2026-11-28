import { Button, Chip, Typography, useThemeColor } from 'heroui-native';
import { useState, type ReactNode } from 'react';
import { Image, Pressable, ScrollView, useWindowDimensions, View } from 'react-native';
import Svg, { Path, Rect } from 'react-native-svg';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Icon } from './icons';

// Shown over the camera before the very first tray photo (and from the "?" buttons): what has
// to be in the picture (the whole tray, the paper tag) and from where (straight above).
// The tag is the only way the server knows the menu, so a photo without it can't be used.
export function PhotoGuide({ onDone, doneLabel = 'Rozumím, vyfotit' }: { onDone: () => void; doneLabel?: string }) {
  const insets = useSafeAreaInsets();
  const { width, height } = useWindowDimensions();
  const [tray, setTray] = useState<keyof typeof TRAYS>('Sn');
  // Content column up to 560 wide (tablets); the picture at most ~38 % of the screen height so
  // the rules stay in view on short phones. The height is explicit: a require()d image otherwise
  // keeps its pixel height (675) and aspectRatio is ignored.
  const column = Math.min(width, 560) - 40;
  const pictureWidth = Math.round(Math.min(column, height * 0.38 * (4 / 3)));
  return (
    <View className="flex-1 bg-background" style={{ paddingTop: insets.top + 8 }}>
      <ScrollView className="flex-1" contentContainerClassName="w-full max-w-[560px] self-center gap-4 px-5 pb-4">
        <Typography.Heading type="h3">Jak vyfotit tác</Typography.Heading>
        <View className="items-center gap-3">
          <Image
            source={TRAYS[tray].image}
            accessible
            accessibilityLabel={TRAYS[tray].label}
            resizeMode="cover"
            style={{ width: pictureWidth, height: Math.round(pictureWidth * 0.75), borderRadius: 24 }}
          />
          <View className="flex-row gap-2">
            {(Object.keys(TRAYS) as (keyof typeof TRAYS)[]).map((k) => (
              <Pressable key={k} onPress={() => setTray(k)} accessibilityRole="radio" accessibilityState={{ selected: k === tray }}>
                <Chip size="md" variant={k === tray ? 'primary' : 'soft'} color={k === tray ? 'accent' : 'default'}>
                  {TRAYS[k].title}
                </Chip>
              </Pressable>
            ))}
          </View>
        </View>
        <Rule icon={<Icon name="qr" size={22} tone="accent" />} title="Celý tác v záběru">
          Všechny talíře, misky i okraje tácu.
        </Rule>
        <Rule icon={<TagIcon />} title="Lísteček musí být vidět">
          Papírová cedulka s dietou a jídlem. Nic na ní nesmí ležet.
        </Rule>
        <Rule icon={<FromAboveIcon />} title="Foťte přímo shora">
          Telefon držte rovně nad tácem, jako ptačí pohled.
        </Rule>
      </ScrollView>
      <View className="border-t border-border px-4 pt-3" style={{ paddingBottom: insets.bottom + 12 }}>
        <Button size="lg" onPress={onDone}>
          <Button.Label>{doneLabel}</Button.Label>
        </Button>
      </View>
    </View>
  );
}

function Rule({ icon, title, children }: { icon: ReactNode; title: string; children: string }) {
  return (
    <View className="flex-row items-center gap-3">
      <View className="size-12 items-center justify-center rounded-2xl bg-accent-soft">{icon}</View>
      <View className="flex-1">
        <Typography weight="semibold">{title}</Typography>
        <Typography type="body-sm" color="muted">
          {children}
        </Typography>
      </View>
    </View>
  );
}

// Higgsfield illustrations (assets/guide) drawn after the kitchen's real trays (hackathon photos):
// slate compartment tray, white plate, the paper tag with the diet number. Synthetic, no patients.
const TRAYS = {
  Sn: {
    title: 'Snídaně',
    image: require('../assets/guide/tray-breakfast.jpg') as number,
    label: 'Ilustrace: tác se snídaní shora, chléb, šunka, máslo, jablko a lísteček s dietou, v rámečku fotoaparátu',
  },
  Ob: {
    title: 'Oběd',
    image: require('../assets/guide/tray-lunch.jpg') as number,
    label: 'Ilustrace: tác s obědem shora, talíř s rýží a masem, polévka a lísteček s dietou, v rámečku fotoaparátu',
  },
} as const;

function TagIcon() {
  const accent = useThemeColor('accent');
  return (
    <Svg width={24} height={24} viewBox="0 0 24 24">
      <Rect x={3} y={6} width={18} height={12} rx={2} fill="none" stroke={accent} strokeWidth={2} />
      <Path d="M7 10h6M7 14h10" stroke={accent} strokeWidth={2} strokeLinecap="round" />
    </Svg>
  );
}

// Side view: the phone held flat above the tray, looking straight down.
function FromAboveIcon() {
  const accent = useThemeColor('accent');
  return (
    <Svg width={26} height={26} viewBox="0 0 24 24">
      <Rect x={6} y={2} width={12} height={3} rx={1} fill={accent} />
      <Path d="M12 7v8m-3-3 3 3 3-3" fill="none" stroke={accent} strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" />
      <Path d="M2 20h20" stroke={accent} strokeWidth={2.5} strokeLinecap="round" />
    </Svg>
  );
}
