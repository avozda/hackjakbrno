import { useThemeColor } from 'heroui-native';
import Svg, { Circle, Path, Rect } from 'react-native-svg';

// Small stroke icons (the set used in the design canvas). HeroUI ships no icon set.
export type IconName = 'home' | 'list' | 'plus' | 'minus' | 'camera' | 'check' | 'back' | 'chevron' | 'qr' | 'user' | 'chart';

// `tone` names a theme colour, so icons follow light/dark mode (e.g. 'accent-foreground' on a primary button).
type Props = { name: IconName; size?: number; tone?: 'foreground' | 'accent-foreground' | 'accent' | 'success' | 'muted' };

export function Icon({ name, size = 20, tone = 'foreground' }: Props) {
  const stroke = useThemeColor(tone);
  const common = { fill: 'none', stroke, strokeWidth: 2, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const };
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" accessibilityElementsHidden importantForAccessibility="no">
      {name === 'home' && (
        <>
          <Path d="M3 10 12 3l9 7v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" {...common} />
          <Path d="M9 21v-7h6v7" {...common} />
        </>
      )}
      {name === 'list' && (
        <>
          <Rect x={3} y={4} width={18} height={16} rx={3} {...common} />
          <Path d="M8 9h9M8 14h9" {...common} />
        </>
      )}
      {name === 'plus' && <Path d="M12 5v14M5 12h14" {...common} strokeWidth={2.4} />}
      {name === 'minus' && <Path d="M5 12h14" {...common} strokeWidth={2.4} />}
      {name === 'camera' && (
        <>
          <Path d="M3 8a2 2 0 0 1 2-2h3l2-2h4l2 2h3a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" {...common} />
          <Circle cx={12} cy={13} r={3.5} {...common} />
        </>
      )}
      {name === 'check' && <Path d="m5 12 5 5L20 7" {...common} strokeWidth={2.4} />}
      {name === 'back' && <Path d="m15 5-7 7 7 7" {...common} />}
      {name === 'chevron' && <Path d="m9 5 7 7-7 7" {...common} />}
      {name === 'qr' && (
        <>
          <Path d="M3 9V3h6M15 3h6v6M21 15v6h-6M9 21H3v-6" {...common} />
          <Rect x={7} y={7} width={4} height={4} {...common} />
        </>
      )}
      {name === 'user' && (
        <>
          <Circle cx={12} cy={8} r={4} {...common} />
          <Path d="M4 21c0-4 3.6-7 8-7s8 3 8 7" {...common} />
        </>
      )}
      {name === 'chart' && (
        <>
          <Path d="M4 20h16" {...common} />
          <Rect x={5} y={12} width={3} height={8} rx={1} {...common} />
          <Rect x={10.5} y={7} width={3} height={13} rx={1} {...common} />
          <Rect x={16} y={4} width={3} height={16} rx={1} {...common} />
        </>
      )}
    </Svg>
  );
}
