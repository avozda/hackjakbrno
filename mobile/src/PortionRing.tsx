import { useThemeColor } from 'heroui-native';
import { useMemo } from 'react';
import { SvgXml } from 'react-native-svg';

import { MASCOT_LIGHT } from './mascotSvg';

// The plate of the wordmark without a face: its rim shows the eaten share of a portion, clockwise
// from 12 o'clock. Used where the number is clinical (meal rows, nutrient card), so no mascot there.
// Same proportions as the mascot's plate in docs/maskot/make_maskot.py. Decorative: the text next
// to it carries the value, so it is hidden from screen readers.
const BOX = 202;
const C = BOX / 2;
const R = 88;
const CIRC = 2 * Math.PI * R;

type Props = {
  fraction: number | null; // eaten part of the portion, 0-1; null = unknown (empty rim)
  low?: boolean; // at or under the low-intake line: warning colour instead of the accent
  size?: number;
};

export function PortionRing({ fraction, low = false, size = 40 }: Props) {
  const accent = useThemeColor('accent');
  const warning = useThemeColor('warning');
  const xml = useMemo(() => {
    const eaten = Math.min(Math.max(fraction ?? 0, 0), 1);
    const color = low ? warning : accent;
    let rim = `<circle cx="${C}" cy="${C}" r="${R}" fill="${MASCOT_LIGHT.plate}" stroke="${MASCOT_LIGHT.track}" stroke-width="13"/>`;
    if (eaten >= 1) {
      rim += `<circle cx="${C}" cy="${C}" r="${R}" fill="none" stroke="${color}" stroke-width="13"/>`;
    } else if (eaten > 0) {
      rim +=
        `<circle cx="${C}" cy="${C}" r="${R}" fill="none" stroke="${color}" stroke-width="13" ` +
        `stroke-linecap="round" stroke-dasharray="${(eaten * CIRC).toFixed(1)} ${CIRC.toFixed(1)}" ` +
        `transform="rotate(-90 ${C} ${C})"/>`;
    }
    rim += `<circle cx="${C}" cy="${C}" r="60" fill="none" stroke="${MASCOT_LIGHT.rim}" stroke-width="3"/>`;
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${BOX} ${BOX}">${rim}</svg>`;
  }, [fraction, low, accent, warning]);
  return <SvgXml xml={xml} width={size} height={size} accessibilityElementsHidden importantForAccessibility="no" />;
}
