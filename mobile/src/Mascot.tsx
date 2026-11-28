import { Spinner, Typography, useThemeColor } from 'heroui-native';
import { useMemo } from 'react';
import { View } from 'react-native';
import { SvgXml } from 'react-native-svg';

import { MASCOT_LIGHT, dotSvg, mascotSvg, type MascotColors, type MascotMood } from './mascotSvg';

// Porcík, the porce. mascot: the white plate from the FNUSA tray, which is also the dot of the
// wordmark. Decorative, so hidden from screen readers; the text next to it carries the message.
// The shapes live in docs/maskot/make_maskot.py (preview: docs/maskot/nahled.html).

// Accent and warning follow the theme; plate, ink and tray slate are the mascot's own colours.
// The app is light-only (app.json); mascotSvg.ts also has MASCOT_DARK for when that changes.
function useMascotColors(): MascotColors {
  const red = useThemeColor('accent');
  const warn = useThemeColor('warning');
  return useMemo(() => ({ ...MASCOT_LIGHT, red, warn }), [red, warn]);
}

type Props = {
  mood?: MascotMood;
  size?: number;
  fraction?: number; // eaten part of the portion (0-1) shown on the rim; default: the mood's own
};

export function Mascot({ mood = 'default', size = 160, fraction }: Props) {
  const colors = useMascotColors();
  const xml = useMemo(() => mascotSvg(mood, colors, fraction), [mood, colors, fraction]);
  return <SvgXml xml={xml} width={size} height={size} accessibilityElementsHidden importantForAccessibility="no" />;
}

// Empty list or chart: a small mascot above one muted line.
export function MascotEmpty({ text }: { text: string }) {
  return (
    <View className="items-center gap-1 py-4">
      <Mascot size={72} />
      <Typography color="muted" align="center">
        {text}
      </Typography>
    </View>
  );
}

// Whole-screen or in-page loading: the thinking mascot with a small spinner under it.
export function MascotLoading({ fill = true }: { fill?: boolean }) {
  return (
    <View className={`items-center justify-center gap-2 ${fill ? 'flex-1 bg-background' : 'py-8'}`}>
      <Mascot mood="thinking" size={120} />
      <Spinner size="sm" />
    </View>
  );
}

// The dot of the wordmark: just the plate with a face, readable from 12 px up.
export function MascotDot({ size = 12 }: { size?: number }) {
  const colors = useMascotColors();
  const xml = useMemo(() => dotSvg(colors), [colors]);
  return <SvgXml xml={xml} width={size} height={size} accessibilityElementsHidden importantForAccessibility="no" />;
}
