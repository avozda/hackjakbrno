import { useMemo, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import type { LeftoverResult, Recipe } from './api';

// Per-item result of the leftover estimate. The nurse can correct each item with quarter
// buttons ("eaten: 0 ¼ ½ ¾ all"); totals update live and Confirm stores the corrected values.

const QUARTERS = [0, 0.25, 0.5, 0.75, 1];
const QUARTER_LABEL = ['0', '¼', '½', '¾', 'all'];
const KJ_PER_KCAL = 4.184;

type Props = {
  result: LeftoverResult;
  recipes: Recipe[];
  busy: boolean;
  onConfirm: (fractionsLeft: number[]) => void;
};

export function LeftoversCard({ result, recipes, busy, onConfirm }: Props) {
  const [left, setLeft] = useState<number[]>(() => result.items.map((i) => i.fraction_left));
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
      energyPct: servedKj ? Math.round((100 * kj) / servedKj) : 0,
      proteinPct: servedProtein ? Math.round((100 * protein) / servedProtein) : 0,
    };
  }, [left, recipes]);

  return (
    <View style={styles.card}>
      <Text style={styles.title}>{confirmed ? 'Eaten (confirmed)' : 'Eaten — check and confirm'}</Text>
      {result.items.map((item, i) => {
        const eaten = 1 - (left[i] ?? 1);
        const nearest = QUARTERS.reduce((a, b) => (Math.abs(b - eaten) < Math.abs(a - eaten) ? b : a));
        const unsure = item.confidence === 'low' && !confirmed;
        return (
          <View key={item.index} style={[styles.row, unsure && styles.unsure]}>
            <Text style={styles.name} numberOfLines={2}>
              {item.name.replace(/^\*+/, '')}
            </Text>
            {!!item.note && <Text style={styles.note}>{item.note}</Text>}
            <View style={styles.quarters}>
              <Text style={styles.note}>eaten</Text>
              {QUARTERS.map((q, k) => (
                <Pressable
                  key={q}
                  disabled={busy || confirmed}
                  onPress={() => setLeft((prev) => prev.map((v, j) => (j === i ? 1 - q : v)))}
                  style={[styles.q, nearest === q && styles.qOn]}
                >
                  <Text style={[styles.qText, nearest === q && styles.qTextOn]}>{QUARTER_LABEL[k]}</Text>
                </Pressable>
              ))}
              <Text style={styles.pct}>{Math.round(eaten * 100)}%</Text>
            </View>
          </View>
        );
      })}
      <Text style={styles.totals}>
        {totals.kcal} kcal ({totals.energyPct}%) · protein {totals.protein} g ({totals.proteinPct}%)
      </Text>
      {totals.energyPct <= 50 && <Text style={styles.alert}>⚠ Half the meal or less</Text>}
      {result.warnings.map((w) => (
        <Text key={w} style={styles.warning}>
          ⚠ {w}
        </Text>
      ))}
      {!confirmed && (
        <Pressable
          onPress={() => onConfirm(left)}
          disabled={busy}
          style={({ pressed }) => [styles.confirm, (pressed || busy) && { opacity: 0.6 }]}
        >
          {busy ? <ActivityIndicator color="#fff" /> : <Text style={styles.confirmText}>Confirm</Text>}
        </Pressable>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { alignSelf: 'stretch', backgroundColor: '#f6f8fa', borderRadius: 12, padding: 12, gap: 8 },
  title: { fontSize: 16, fontWeight: '600' },
  row: { gap: 4, paddingVertical: 6, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: '#d0d7de' },
  unsure: { backgroundColor: '#fff4e5', borderRadius: 8, paddingHorizontal: 6 },
  name: { fontSize: 14, fontWeight: '500', color: '#222' },
  note: { fontSize: 12, color: '#666' },
  quarters: { flexDirection: 'row', alignItems: 'center', gap: 4, flexWrap: 'wrap' },
  q: { minWidth: 36, paddingVertical: 6, borderRadius: 8, borderWidth: 1, borderColor: '#c4cbd3', alignItems: 'center' },
  qOn: { backgroundColor: '#1f6feb', borderColor: '#1f6feb' },
  qText: { fontSize: 14, color: '#333' },
  qTextOn: { color: '#fff', fontWeight: '600' },
  pct: { fontSize: 12, color: '#666', marginLeft: 4, fontVariant: ['tabular-nums'] },
  totals: { fontSize: 14, fontWeight: '600', marginTop: 4 },
  alert: { fontSize: 14, color: '#c62828', fontWeight: '600' },
  warning: { fontSize: 13, color: '#b26a00' },
  confirm: { backgroundColor: '#1a7f37', paddingVertical: 12, borderRadius: 999, alignItems: 'center', marginTop: 4 },
  confirmText: { color: '#fff', fontSize: 16, fontWeight: '600' },
});
