import { Button, Typography, useThemeColor } from 'heroui-native';
import type { ReactNode } from 'react';
import { Image, ScrollView, View } from 'react-native';
import Svg, { Path, Rect } from 'react-native-svg';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Icon } from './icons';

// Shown over the camera before the very first tray photo (and from the "?" buttons): what has
// to be in the picture (the whole tray, the paper tag), from where (straight above), and that
// the patient is identified by the wristband on their hand, not by anything on the tray. The tag is the only way
// the server knows the menu, so a photo without it can't be used.
export function PhotoGuide({ onDone, doneLabel = 'Rozumím, vyfotit' }: { onDone: () => void; doneLabel?: string }) {
  const insets = useSafeAreaInsets();
  return (
    <View className="flex-1 bg-background" style={{ paddingTop: insets.top + 8 }}>
      <ScrollView className="flex-1" contentContainerClassName="gap-4 px-5 pb-4">
        <Typography.Heading type="h3">Jak vyfotit tác</Typography.Heading>
        <Illustration
          source={require('../assets/guide/tray.jpg')}
          label="Ilustrace: celý tác shora s talířem, polévkou, pečivem a lístečkem, v rámečku fotoaparátu"
        />
        <Rule icon={<Icon name="qr" size={22} tone="accent" />} title="Celý tác v záběru">
          Všechny talíře, misky i okraje tácu.
        </Rule>
        <Rule icon={<TagIcon />} title="Lísteček musí být vidět">
          Papírová cedulka s dietou a jídlem. Nic na ní nesmí ležet.
        </Rule>
        <Rule icon={<FromAboveIcon />} title="Foťte přímo shora">
          Telefon držte rovně nad tácem, jako ptačí pohled.
        </Rule>
        <Illustration
          source={require('../assets/guide/wristband.jpg')}
          label="Ilustrace: náramek s QR kódem na ruce pacienta, telefon ho skenuje"
        />
        <Rule icon={<Icon name="user" size={22} tone="accent" />} title="Náramek máte na ruce">
          Podle něj appka pozná, že je jídlo vaše. Na tác ho nedávejte, fotí se jen jídlo s lístečkem.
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

// Higgsfield illustrations (assets/guide), 4:3, on a light card so they also sit well in dark mode.
function Illustration({ source, label }: { source: number; label: string }) {
  return (
    <Image
      source={source}
      accessible
      accessibilityLabel={label}
      resizeMode="cover"
      className="w-full rounded-3xl"
      style={{ aspectRatio: 4 / 3 }}
    />
  );
}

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
