import { Button, Chip, Typography, useThemeColor } from 'heroui-native';
import { useEffect, useState, type ReactNode } from 'react';
import { ScrollView, useWindowDimensions, View } from 'react-native';
import Animated, { useAnimatedStyle, useSharedValue, withTiming } from 'react-native-reanimated';
import Svg, { Path, Rect } from 'react-native-svg';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { t } from './i18n';
import { Icon } from './icons';
import { TopBar } from './layout';

// Shown over the camera before the very first tray photo (and from the "?" buttons): what has
// to be in the picture (the whole tray, the paper tag) and from where (straight above).
// The tag is the only way the server knows the menu, so a photo without it can't be used.
// onBack: the back arrow (and the edge swipe), for leaving without going on, e.g. a camera opened by mistake.
type Props = { onDone: () => void; onBack: () => void; doneLabel?: string };

export function PhotoGuide({ onDone, onBack, doneLabel = t('guide.doneShoot') }: Props) {
  const insets = useSafeAreaInsets();
  const { width, height } = useWindowDimensions();
  const [tray, setTray] = useState<keyof typeof TRAYS>('Sn');
  // Content column up to 560 wide (tablets); the picture at most ~38 % of the screen height so
  // the rules stay in view on short phones. The height is explicit: a require()d image otherwise
  // keeps its pixel height (675) and aspectRatio is ignored.
  const column = Math.min(width, 560) - 40;
  const pictureWidth = Math.round(Math.min(column, height * 0.38 * (4 / 3)));
  return (
    <View className="flex-1 bg-background">
      <TopBar onBack={onBack} title={t('guide.title')} />
      <ScrollView className="flex-1" contentContainerClassName="w-full max-w-[560px] self-center gap-4 px-5 pt-4 pb-4">
        <View className="items-center gap-3">
          <View style={{ width: pictureWidth, height: Math.round(pictureWidth * 0.75) }}>
            {(Object.keys(TRAYS) as (keyof typeof TRAYS)[]).map((k) => (
              <TrayPicture key={k} tray={k} shown={k === tray} />
            ))}
          </View>
          <View className="flex-row gap-2">
            {(Object.keys(TRAYS) as (keyof typeof TRAYS)[]).map((k) => (
              <Chip
                key={k}
                size="md"
                variant={k === tray ? 'primary' : 'soft'}
                color={k === tray ? 'accent' : 'default'}
                onPress={() => setTray(k)}
                accessibilityRole="radio"
                accessibilityState={{ selected: k === tray }}
              >
                {t(TRAYS[k].title)}
              </Chip>
            ))}
          </View>
        </View>
        <Rule icon={<Icon name="qr" size={22} tone="accent" />} title={t('guide.rule1.title')}>
          {t('guide.rule1.text')}
        </Rule>
        <Rule icon={<TagIcon />} title={t('guide.rule2.title')}>
          {t('guide.rule2.text')}
        </Rule>
        <Rule icon={<FromAboveIcon />} title={t('guide.rule3.title')}>
          {t('guide.rule3.text')}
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

// Both trays sit on top of each other; switching cross-fades them instead of swapping the picture.
function TrayPicture({ tray, shown }: { tray: keyof typeof TRAYS; shown: boolean }) {
  const opacity = useSharedValue(shown ? 1 : 0);
  useEffect(() => {
    opacity.value = withTiming(shown ? 1 : 0, { duration: 260 });
  }, [shown, opacity]);
  const style = useAnimatedStyle(() => ({ opacity: opacity.value }));
  return (
    <Animated.Image
      source={TRAYS[tray].image}
      accessible={shown}
      accessibilityElementsHidden={!shown}
      accessibilityLabel={t(TRAYS[tray].label)}
      resizeMode="cover"
      style={[{ position: 'absolute', width: '100%', height: '100%', borderRadius: 24 }, style]}
    />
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
    title: 'meal.Sn',
    image: require('../assets/guide/tray-breakfast.jpg') as number,
    label: 'guide.breakfastImage',
  },
  Ob: {
    title: 'meal.Ob',
    image: require('../assets/guide/tray-lunch.jpg') as number,
    label: 'guide.lunchImage',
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
