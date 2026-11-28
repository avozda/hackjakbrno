import { useMemo, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import type { LeftoverItem, LeftoverResult, Recipe } from './api';
import { c } from './theme';
import { Banner, Chip } from './ui';

// Per-item result of the leftover estimate. The nurse corrects each item with big choices
// (nic / polovina / vše, more: čtvrt / tři čtvrtiny); totals update live and Confirm stores the
// corrected fractions left, exactly as before.

const MAIN = [
  { eaten: 0, label: 'Nic' },
  { eaten: 0.5, label: 'Polovina' },
  { eaten: 1, label: 'Vše' },
];
const MORE = [
  { eaten: 0.25, label: 'Čtvrt' },
  { eaten: 0.75, label: 'Tři čtvrtiny' },
];
const KJ_PER_KCAL = 4.184;

const CONFIDENCE: Record<LeftoverItem['confidence'], { text: string; kind: 'ok' | 'warn' | 'info' }> = {
  high: { text: 'Jistota vysoká', kind: 'ok' },
  medium: { text: 'Jistota střední', kind: 'ok' },
  low: { text: 'Nízká jistota · zkontrolujte', kind: 'warn' },
  confirmed: { text: 'Potvrzeno sestrou', kind: 'info' },
};

type Props = {
  result: LeftoverResult;
  recipes: Recipe[];
  busy: boolean;
  onConfirm: (fractionsLeft: number[]) => void;
};

export function LeftoversCard({ result, recipes, busy, onConfirm }: Props) {
  const [left, setLeft] = useState<number[]>(() => result.items.map((i) => i.fraction_left));
  const [touched, setTouched] = useState<boolean[]>(() => result.items.map(() => false));
  const [more, setMore] = useState<number | null>(null);
  const confirmed = !!result.confirmed;

  const totals = useMemo(() => {
    let kj = 0, protein = 0, servedKj = 0, servedProtein = 0;
    recipes.forEach((r, i) => {
      const eaten = 1 - (left[i] ?? 1);
      kj += r.energy_kj * eaten;
      protein += r.protein_g * eaten;
      servedKj += r.energy_kj;
      servedProtein += r.protein_g;
    });
    return {
      kcal: Math.round(kj / KJ_PER_KCAL),
      protein: Math.round(protein * 10) / 10,
      energyPct: servedKj ? Math.round((100 * kj) / servedKj) : null,
      proteinPct: servedProtein ? Math.round((100 * protein) / servedProtein) : null,
    };
  }, [left, recipes]);

  function pick(i: number, eaten: number) {
    setLeft((prev) => prev.map((v, j) => (j === i ? 1 - eaten : v)));
    setTouched((prev) => prev.map((v, j) => v || j === i));
    setMore(null);
  }

  return (
    <View style={styles.card}>
      <View style={[styles.badge, confirmed && styles.badgeDone]}>
        <Text style={[styles.badgeText, confirmed && { color: c.okText }]}>
          {confirmed ? '✓ Potvrzený záznam' : '≈ Odhad modelu · zkontrolujte a potvrďte'}
        </Text>
      </View>
      {result.needs_confirmation && !confirmed && (
        <Banner kind="warn">
          <Text style={styles.warnText}>Některé složky mají nízkou jistotu. Zkontrolujte zvýrazněné řádky.</Text>
        </Banner>
      )}
      {result.items.map((item, i) => {
        const eaten = 1 - (left[i] ?? 1);
        const unsure = item.confidence === 'low' && !confirmed && !touched[i];
        const conf = touched[i] && !confirmed ? { text: 'Upraveno sestrou', kind: 'info' as const } : CONFIDENCE[item.confidence];
        return (
          <View key={item.index} style={[styles.row, unsure && styles.unsure]}>
            <View style={styles.rowHead}>
              <Text style={styles.name} numberOfLines={2}>
                {item.name.replace(/^\*+/, '')}
              </Text>
              <Text style={styles.pct}>{Math.round(eaten * 100)} %</Text>
            </View>
            <View style={styles.track}>
              <View style={[styles.fill, { width: `${Math.round(eaten * 100)}%` }, unsure && { backgroundColor: c.warnLine }]} />
            </View>
            <View style={styles.rowFoot}>
              {!!item.note && <Text style={styles.note}>{item.note}</Text>}
              <Chip text={conf.text} kind={conf.kind} />
            </View>
            {!confirmed && (
              <>
                <View style={styles.opts}>
                  {MAIN.map((o) => (
                    <Choice key={o.label} label={o.label} on={Math.abs(eaten - o.eaten) < 0.01} disabled={busy} onPress={() => pick(i, o.eaten)} />
                  ))}
                  <Choice label={more === i ? 'Méně' : 'Další'} on={false} disabled={busy} onPress={() => setMore(more === i ? null : i)} />
                </View>
                {more === i && (
                  <View style={styles.opts}>
                    {MORE.map((o) => (
                      <Choice key={o.label} label={o.label} on={Math.abs(eaten - o.eaten) < 0.01} disabled={busy} onPress={() => pick(i, o.eaten)} />
                    ))}
                  </View>
                )}
              </>
            )}
          </View>
        );
      })}

      <View style={styles.totals}>
        <Text style={styles.totLabel}>{confirmed ? 'Přijatá energie' : 'Odhad přijaté energie'}</Text>
        {totals.energyPct === null ? (
          <Text style={styles.totWarn}>Živiny nelze spočítat – chybí receptura.</Text>
        ) : (
          <>
            <Text style={styles.totMain}>
              {confirmed ? '' : '≈ '}
              {totals.kcal} kcal <Text style={styles.totProt}>· {totals.protein} g bílkovin</Text>
            </Text>
            <Text style={styles.totSub}>
              {totals.energyPct} % energie · {totals.proteinPct ?? '—'} % bílkovin z podané porce
            </Text>
            {totals.energyPct <= 50 && <Text style={styles.totWarn}>⚠ Snědena polovina jídla nebo méně</Text>}
          </>
        )}
      </View>
      {result.warnings.map((w) => (
        <Text key={w} style={styles.warning}>
          ⚠ {w}
        </Text>
      ))}
      {!confirmed && (
        <Pressable
          accessibilityRole="button"
          onPress={() => onConfirm(left)}
          disabled={busy}
          style={({ pressed }) => [styles.confirm, (pressed || busy) && { opacity: 0.6 }]}
        >
          {busy ? <ActivityIndicator color="#fff" /> : <Text style={styles.confirmText}>Potvrdit a uložit</Text>}
        </Pressable>
      )}
    </View>
  );
}

function Choice({ label, on, disabled, onPress }: { label: string; on: boolean; disabled: boolean; onPress: () => void }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected: on, disabled }}
      disabled={disabled}
      onPress={onPress}
      style={[styles.opt, on && styles.optOn]}
    >
      <Text style={[styles.optText, on && { color: c.onPrimary }]}>{on ? `✓ ${label}` : label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: { alignSelf: 'stretch', gap: 10 },
  badge: { borderWidth: 2, borderStyle: 'dashed', borderColor: c.primary, backgroundColor: c.primarySoft, borderRadius: 12, padding: 8 },
  badgeDone: { borderStyle: 'solid', borderColor: c.okLine, backgroundColor: c.okBg },
  badgeText: { color: c.primaryInk, fontWeight: '700', fontSize: 14 },
  warnText: { color: c.warnText, fontSize: 13, fontWeight: '600' },
  row: { backgroundColor: c.surface, borderWidth: 1, borderColor: c.line, borderRadius: 17, padding: 12, gap: 8 },
  unsure: { backgroundColor: c.warnBg, borderColor: c.warnLine, borderWidth: 2 },
  rowHead: { flexDirection: 'row', alignItems: 'baseline', gap: 8 },
  rowFoot: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' },
  name: { flex: 1, fontSize: 16, fontWeight: '700', color: c.text },
  pct: { fontSize: 21, fontWeight: '800', color: c.primaryInk },
  note: { flex: 1, fontSize: 13, color: c.text2 },
  track: { height: 6, borderRadius: 3, backgroundColor: c.surface2, overflow: 'hidden' },
  fill: { height: 6, backgroundColor: c.primary },
  opts: { flexDirection: 'row', gap: 6 },
  opt: { flex: 1, minHeight: 48, borderRadius: 12, borderWidth: 1, borderColor: c.lineStrong, backgroundColor: c.surface, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 4 },
  optOn: { backgroundColor: c.primary, borderColor: c.primary },
  optText: { fontSize: 14, fontWeight: '700', color: c.text },
  totals: { backgroundColor: c.deep, borderRadius: 19, padding: 12, gap: 2 },
  totLabel: { color: c.deepSub, fontSize: 12 },
  totMain: { color: '#fff', fontSize: 21, fontWeight: '700' },
  totProt: { color: '#fff', fontSize: 15, fontWeight: '600' },
  totSub: { color: c.deepSub, fontSize: 12 },
  totWarn: { color: c.deepWarn, fontSize: 13, fontWeight: '600' },
  warning: { fontSize: 13, color: c.warnText },
  confirm: { backgroundColor: c.primary, minHeight: 56, borderRadius: 15, alignItems: 'center', justifyContent: 'center' },
  confirmText: { color: '#fff', fontSize: 16, fontWeight: '700' },
});
