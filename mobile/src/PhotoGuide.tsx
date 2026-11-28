import { Button, Typography, useThemeColor } from 'heroui-native';
import type { ReactNode } from 'react';
import { ScrollView, View } from 'react-native';
import Svg, { Circle, Ellipse, Line, Path, Rect, Text as SvgText } from 'react-native-svg';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Icon } from './icons';

// Shown over the camera before the very first tray photo: what has to be in the picture
// (the whole tray, the paper tag) and from where (straight above). The tag is the only way
// the server knows the menu, so a photo without it can't be used.
export function PhotoGuide({ onDone, doneLabel = 'Rozumím, vyfotit' }: { onDone: () => void; doneLabel?: string }) {
  const insets = useSafeAreaInsets();
  return (
    <View className="flex-1 bg-background" style={{ paddingTop: insets.top + 8 }}>
      <ScrollView className="flex-1" contentContainerClassName="gap-4 px-5 pb-4">
        <Typography.Heading type="h3">Jak vyfotit tác</Typography.Heading>
        <TrayFromAbove />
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

// A served tray seen from above inside the camera frame: plate, soup, bread and the paper tag.
function TrayFromAbove() {
  const [accent, tray, plate, line, food, muted] = useThemeColor([
    'accent',
    'surface-secondary',
    'background',
    'border',
    'warning',
    'muted',
  ]);
  const corner = { stroke: accent, strokeWidth: 4, strokeLinecap: 'round' as const, fill: 'none' };
  return (
    <View
      accessible
      accessibilityLabel="Ilustrace: celý tác shora s talířem, polévkou, pečivem a papírovým lístečkem"
      className="items-center rounded-3xl bg-surface p-2"
    >
      <Svg width="100%" height={230} viewBox="0 0 300 230">
        {/* camera frame */}
        <Path d="M10 34V14h20M270 14h20v20M290 196v20h-20M30 216H10v-20" {...corner} />
        {/* tray */}
        <Rect x={24} y={28} width={252} height={174} rx={16} fill={tray} stroke={line} strokeWidth={2} />
        {/* main plate */}
        <Circle cx={100} cy={108} r={58} fill={plate} stroke={line} strokeWidth={2} />
        <Circle cx={100} cy={108} r={46} fill="none" stroke={line} strokeWidth={1} />
        <Ellipse cx={84} cy={98} rx={24} ry={16} fill={food} opacity={0.85} />
        <Circle cx={118} cy={118} r={10} fill={food} opacity={0.55} />
        <Circle cx={104} cy={132} r={9} fill={food} opacity={0.55} />
        <Circle cx={124} cy={94} r={8} fill={food} opacity={0.55} />
        {/* soup */}
        <Circle cx={214} cy={72} r={30} fill={plate} stroke={line} strokeWidth={2} />
        <Circle cx={214} cy={72} r={21} fill={food} opacity={0.4} />
        {/* bread */}
        <Rect x={182} y={112} width={60} height={30} rx={10} fill={food} opacity={0.7} />
        {/* paper tag */}
        <Rect x={170} y={152} width={92} height={38} rx={4} fill="#ffffff" stroke={accent} strokeWidth={3} />
        <SvgText x={180} y={168} fontSize={12} fontWeight="bold" fill="#1f1f1f">
          3 / Ob
        </SvgText>
        <Line x1={180} y1={179} x2={250} y2={179} stroke="#9a9a9a" strokeWidth={2} />
        <SvgText x={216} y={224} fontSize={12} fontWeight="bold" fill={accent} textAnchor="middle">
          lísteček
        </SvgText>
        <SvgText x={150} y={12} fontSize={11} fill={muted} textAnchor="middle">
          celý tác v záběru
        </SvgText>
      </Svg>
    </View>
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
