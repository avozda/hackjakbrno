import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import type { Patient } from './api';
import { MEALS, type TrayStage } from './PatientScreen';
import { c } from './theme';
import { AppHeader, BottomNav, Btn, Chip, s as ui, type Tab } from './ui';

// Trays handled on this phone during the shift (memory only). The server stays the source of
// truth: opening a row re-reads the patient's open tray.
export type Entry = { patient: Patient; stage: TrayStage; meal: string | null; time: string };

const STATUS: Record<TrayStage, { text: string; color: string }> = {
  new: { text: 'Čeká na foto před', color: c.text2 },
  waiting: { text: 'Čeká na foto po', color: c.primaryInk },
  ready: { text: 'Ke kontrole · odhad hotový', color: c.primaryInk },
  done: { text: 'Potvrzeno', color: c.okText },
};

const plural = (n: number) => (n === 1 ? 'záznam' : n >= 2 && n <= 4 ? 'záznamy' : 'záznamů');

type Props = { tab: Tab; entries: Entry[]; onTab: (t: Tab) => void; onNew: () => void; onOpen: (e: Entry) => void };

export function HubScreen({ tab, entries, onTab, onNew, onOpen }: Props) {
  const active = entries.filter((e) => e.stage !== 'done');
  const list = tab === 'active' ? active : entries.filter((e) => e.stage === 'done');
  const attention = active.filter((e) => e.stage === 'ready').length;
  return (
    <View style={styles.screen}>
      <AppHeader />
      <ScrollView style={{ flex: 1 }} contentContainerStyle={styles.content} showsVerticalScrollIndicator={false}>
        <Text style={ui.eyebrow}>DNEŠNÍ SLUŽBA</Text>
        <Text style={ui.title}>{tab === 'active' ? 'Aktivní podnosy' : 'Dokončené'}</Text>
        {tab === 'active' && (
          <>
            <View style={styles.summary}>
              <View>
                <Text style={styles.summaryLabel}>Právě rozpracováno</Text>
                <Text style={styles.summaryNum}>{active.length}</Text>
              </View>
              <Text style={styles.summaryAside}>
                <Text style={styles.summaryAsideNum}>{attention}</Text>
                {'\n'}ke kontrole
              </Text>
            </View>
            <Btn label="+  Nový podnos" onPress={onNew} />
          </>
        )}
        <View style={ui.row}>
          <Text style={styles.section}>{tab === 'active' ? 'Podnosy' : 'Potvrzené výdeje'}</Text>
          <Text style={ui.muted}>
            {list.length} {plural(list.length)}
          </Text>
        </View>
        {list.length === 0 && (
          <View style={styles.empty}>
            <Text style={styles.emptyText}>
              {tab === 'active' ? 'Naskenujte náramek pacienta tlačítkem Nový podnos.' : 'Potvrzené podnosy se objeví tady.'}
            </Text>
          </View>
        )}
        {list.map((e) => {
          const st = STATUS[e.stage];
          const ready = e.stage === 'ready';
          return (
            <Pressable
              key={e.patient.patient_id}
              accessibilityRole="button"
              onPress={() => onOpen(e)}
              style={[styles.card, ready && styles.cardReady]}
            >
              <View style={ui.row}>
                <Text style={styles.cardTitle}>Náramek …{e.patient.code.slice(-4)}</Text>
                <Text style={ui.muted}>{e.time}</Text>
              </View>
              <Text style={ui.muted}>{e.meal ? (MEALS[e.meal] ?? e.meal) : 'Jídlo zatím nepřiřazeno'}</Text>
              <View style={ui.row}>
                <Text style={[styles.status, { color: st.color }]}>● {st.text}</Text>
                {ready && <Chip text="Zkontrolovat" kind="info" />}
              </View>
            </Pressable>
          );
        })}
      </ScrollView>
      <BottomNav tab={tab} count={active.length} onTab={onTab} onNew={onNew} />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: c.bg },
  content: { padding: 16, gap: 12, paddingBottom: 32 },
  summary: { backgroundColor: c.deep, borderRadius: 21, padding: 16, flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-end' },
  summaryLabel: { color: c.deepSub, fontSize: 12, fontWeight: '600' },
  summaryNum: { color: '#fff', fontSize: 40, fontWeight: '700', letterSpacing: -2 },
  summaryAside: { color: c.deepSub, fontSize: 12, textAlign: 'right' },
  summaryAsideNum: { color: '#fff', fontSize: 20, fontWeight: '700' },
  section: { fontSize: 15, fontWeight: '700', color: c.text },
  empty: { borderWidth: 1, borderStyle: 'dashed', borderColor: c.lineStrong, borderRadius: 18, padding: 24 },
  emptyText: { textAlign: 'center', color: c.text2 },
  card: { padding: 14, borderRadius: 18, backgroundColor: c.surface, borderWidth: 1, borderColor: c.line, gap: 4 },
  cardReady: { backgroundColor: c.primarySoft, borderColor: c.primary, borderWidth: 2 },
  cardTitle: { fontSize: 16, fontWeight: '700', color: c.text },
  status: { fontSize: 13, fontWeight: '700' },
});
