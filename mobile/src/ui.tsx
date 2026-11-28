import type { ReactNode } from 'react';
import { Platform, Pressable, StatusBar, StyleSheet, Text, View, type ViewStyle } from 'react-native';

import { c, tone, type Tone } from './theme';

// Space for the system status bar (no safe-area dependency in this project).
export const TOP_INSET = Platform.OS === 'ios' ? 50 : (StatusBar.currentHeight ?? 24) + 6;

export function Chip({ text, kind, dashed }: { text: string; kind: Tone; dashed?: boolean }) {
  const t = tone[kind];
  return (
    <View style={[s.chip, { backgroundColor: t.bg, borderColor: t.line, borderStyle: dashed ? 'dashed' : 'solid' }]}>
      <Text style={[s.chipText, { color: t.fg }]}>{text}</Text>
    </View>
  );
}

type BtnProps = { label: string; onPress: () => void; kind?: 'primary' | 'secondary' | 'dark' | 'text'; style?: ViewStyle };

export function Btn({ label, onPress, kind = 'primary', style }: BtnProps) {
  return (
    <Pressable
      accessibilityRole="button"
      onPress={onPress}
      style={({ pressed }) => [s.btn, s[kind], pressed && { opacity: 0.75 }, style]}
    >
      <Text style={[s.btnText, s[`${kind}Text`]]}>{label}</Text>
    </Pressable>
  );
}

// Full header on the hub screens (Aktivní, Dokončené).
export function AppHeader() {
  return (
    <View style={[s.header, { paddingTop: TOP_INSET }]}>
      <Text style={s.brand}>porce.</Text>
      <Text style={s.headerSub}>Evidence stravy</Text>
    </View>
  );
}

// Narrow bar on task screens: back arrow, eyebrow and title.
export function TaskBar({ eyebrow, title, onBack }: { eyebrow: string; title: string; onBack: () => void }) {
  return (
    <View style={[s.task, { paddingTop: TOP_INSET - 6 }]}>
      <Pressable accessibilityRole="button" accessibilityLabel="Zpět" onPress={onBack} style={s.back}>
        <Text style={s.backText}>‹</Text>
      </Pressable>
      <View style={{ flex: 1 }}>
        <Text style={s.taskEyebrow}>{eyebrow}</Text>
        <Text style={s.taskTitle} numberOfLines={1}>
          {title}
        </Text>
      </View>
    </View>
  );
}

export type Tab = 'active' | 'done';

export function BottomNav({ tab, count, onTab, onNew }: { tab: Tab; count: number; onTab: (t: Tab) => void; onNew: () => void }) {
  return (
    <View style={s.nav}>
      <Pressable accessibilityRole="tab" accessibilityState={{ selected: tab === 'active' }} style={s.navItem} onPress={() => onTab('active')}>
        <Text style={[s.navLabel, tab === 'active' && s.navOn]}>Aktivní · {count}</Text>
      </Pressable>
      <Pressable accessibilityRole="button" style={s.navItem} onPress={onNew}>
        <View style={s.navNew}>
          <Text style={s.navNewText}>+</Text>
        </View>
        <Text style={s.navLabel}>Nový</Text>
      </Pressable>
      <Pressable accessibilityRole="tab" accessibilityState={{ selected: tab === 'done' }} style={s.navItem} onPress={() => onTab('done')}>
        <Text style={[s.navLabel, tab === 'done' && s.navOn]}>Dokončené</Text>
      </Pressable>
    </View>
  );
}

export function Banner({ kind, children }: { kind: Tone; children: ReactNode }) {
  const t = tone[kind];
  return <View style={[s.banner, { backgroundColor: t.bg, borderColor: t.line }]}>{children}</View>;
}

export const s = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  chip: { alignSelf: 'flex-start', borderWidth: 1, borderRadius: 999, paddingHorizontal: 8, paddingVertical: 3 },
  chipText: { fontSize: 12, fontWeight: '700' },
  btn: { minHeight: 56, borderRadius: 15, paddingHorizontal: 16, alignItems: 'center', justifyContent: 'center' },
  primary: { backgroundColor: c.primary },
  secondary: { backgroundColor: c.surface, borderWidth: 1, borderColor: c.lineStrong },
  dark: { backgroundColor: c.bar },
  text: { minHeight: 48, paddingHorizontal: 0, alignItems: 'flex-start' },
  btnText: { fontSize: 16, fontWeight: '700' },
  primaryText: { color: c.onPrimary },
  secondaryText: { color: c.text },
  darkText: { color: c.barText },
  textText: { color: c.primaryInk, textDecorationLine: 'underline', fontSize: 15 },
  header: { backgroundColor: c.bar, paddingHorizontal: 18, paddingBottom: 14, gap: 10 },
  brand: { color: c.barText, fontSize: 22, fontWeight: '800', letterSpacing: -1 },
  headerSub: { color: c.barText, fontSize: 15, fontWeight: '600' },
  task: { backgroundColor: c.bar, flexDirection: 'row', alignItems: 'center', gap: 4, paddingRight: 14, paddingBottom: 8 },
  back: { width: 48, height: 48, alignItems: 'center', justifyContent: 'center' },
  backText: { color: c.barText, fontSize: 32, lineHeight: 34 },
  taskEyebrow: { color: c.mint, fontSize: 11, fontWeight: '800', letterSpacing: 1.2, textTransform: 'uppercase' },
  taskTitle: { color: c.barText, fontSize: 16, fontWeight: '600' },
  nav: { height: 64, backgroundColor: c.bar, flexDirection: 'row' },
  navItem: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 3 },
  navLabel: { color: c.barSub, fontSize: 12, fontWeight: '700' },
  navOn: { color: c.mint },
  navNew: { width: 30, height: 30, borderRadius: 10, backgroundColor: c.mint, alignItems: 'center', justifyContent: 'center' },
  navNewText: { color: '#10221A', fontSize: 20, fontWeight: '800', lineHeight: 22 },
  banner: { borderWidth: 1, borderRadius: 16, padding: 12, gap: 4 },
  eyebrow: { fontSize: 11, fontWeight: '800', letterSpacing: 1.6, color: c.eyebrow },
  title: { fontSize: 28, fontWeight: '800', letterSpacing: -1, color: c.text },
  muted: { fontSize: 13, color: c.text2 },
});
