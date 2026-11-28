import { Avatar, Button, Chip, ListGroup, Spinner } from 'heroui-native';
import { useCallback, useEffect, useState } from 'react';
import { Alert as NativeAlert, View } from 'react-native';

import { getPatientStates, type Patient, type PatientState, type TrayState } from '../api';
import { t } from '../i18n';
import { Icon } from '../icons';
import { Notice, Page, TopBar } from '../layout';
import { removeRecentPatients, shortCode, type RecentPatient } from '../storage';
import { friendlyError } from '../text';
import { formatTime, LOW_PERCENT } from './intake';
import { mealName } from './TrayFlow';

// Nurse home once someone has been scanned: the patients from this phone, last opened first,
// with their newest tray. Tap to switch patient, scan only for a new one. A patient whose meal is
// done (or who never got a tray photo) drops off a while after the nurse last opened them, so the
// list holds the current round, not the whole shift. Patients still waiting for a photo stay.

type Row = { patient: RecentPatient; state: PatientState | null };

const POLL_MS = 3000;
const DONE_AFTER_MS = 15 * 60 * 1000;
const DONE_STATES: TrayState['state'][] = ['collected', 'none'];
const TICK_MS = 30 * 1000;

type Props = {
  recent: RecentPatient[];
  onOpen: (patient: Patient) => void;
  onScan: () => void;
  onRecentChange: (list: RecentPatient[]) => void;
  onSwitchRole: () => void;
};

export function RecentPatients({ recent, onOpen, onScan, onRecentChange, onSwitchRole }: Props) {
  const [states, setStates] = useState<Record<string, PatientState>>({});
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const ids = recent.map((p) => p.patient_id).join(',');

  const reload = useCallback(async () => {
    try {
      const list = await getPatientStates(ids ? ids.split(',') : []);
      setStates(Object.fromEntries(list.map((s) => [s.patient_id, s])));
      setError(null);
      const gone = list.filter((s) => !s.found).map((s) => s.patient_id);
      if (gone.length) onRecentChange(await removeRecentPatients(gone));
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setLoaded(true);
    }
  }, [ids, onRecentChange]);

  useEffect(() => {
    reload();
  }, [reload]);

  // Every half minute: drop the patients whose round is over.
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), TICK_MS);
    return () => clearInterval(timer);
  }, []);
  const done = recent
    .filter((p) => {
      const tray = states[p.patient_id]?.tray.state;
      return tray !== undefined && DONE_STATES.includes(tray) && now - p.opened_at > DONE_AFTER_MS;
    })
    .map((p) => p.patient_id)
    .join(',');
  useEffect(() => {
    if (done) removeRecentPatients(done.split(',')).then(onRecentChange);
  }, [done, onRecentChange]);

  const rows: Row[] = recent.map((patient) => ({ patient, state: states[patient.patient_id] ?? null }));
  const pending = rows.some((r) => r.state && ['reading', 'estimating'].includes(r.state.tray.state));

  // Tags and leftovers are read in the background: keep the list fresh until they are done.
  useEffect(() => {
    if (!pending) return;
    const timer = setTimeout(reload, POLL_MS);
    return () => clearTimeout(timer);
  }, [pending, states, reload]);

  function menu(patient: Patient) {
    NativeAlert.alert(t('common.patient', { code: shortCode(patient.code) }), undefined, [
      { text: t('recent.remove'), style: 'destructive', onPress: () => removeRecentPatients([patient.patient_id]).then(onRecentChange) },
      { text: t('common.cancel'), style: 'cancel' },
    ]);
  }

  return (
    <View className="flex-1 bg-background">
      <TopBar title={t('recent.title')} />
      <Page
        refreshing={refreshing}
        onRefresh={async () => {
          setRefreshing(true);
          await reload();
          setRefreshing(false);
        }}
        footer={
          <>
            <Button size="lg" onPress={onScan}>
              <Icon name="qr" tone="accent-foreground" />
              <Button.Label>{t('recent.scanNew')}</Button.Label>
            </Button>
            <Button variant="ghost" size="sm" onPress={onSwitchRole}>
              {t('common.switchView')}
            </Button>
          </>
        }
      >
        {error && <Notice status="danger">{error}</Notice>}
        {!loaded && !error && <Spinner />}
        <ListGroup>
          {rows.map((r) => (
            <PatientRow key={r.patient.patient_id} row={r} onPress={() => onOpen(r.patient)} onLongPress={() => menu(r.patient)} />
          ))}
        </ListGroup>
      </Page>
    </View>
  );
}

function trayText(tray: TrayState): string {
  const meal = mealName(tray.meal) ?? t('common.meal');
  switch (tray.state) {
    case 'none':
      return t('recent.none');
    case 'reading':
      return t('recent.reading');
    case 'failed':
      return t('recent.failed');
    case 'unmatched':
      return t('recent.unmatched');
    case 'served':
      return t('recent.served', { meal });
    case 'estimating':
      return t('recent.estimating', { meal });
    case 'collected':
      return t('recent.collected', { meal });
  }
}

function PatientRow({ row, onPress, onLongPress }: { row: Row; onPress: () => void; onLongPress: () => void }) {
  const { patient, state } = row;
  const tray = state?.tray;
  const pct = tray?.eaten_percent;
  const time = tray?.at && tray.state !== 'none' ? ` · ${formatTime(tray.at)}` : '';
  const code = shortCode(patient.code);
  const title = t('common.patient', { code });
  return (
    <ListGroup.Item onPress={onPress} onLongPress={onLongPress} accessibilityLabel={state?.low_intake ? t('recent.lowA11y', { code }) : title}>
      <ListGroup.ItemPrefix>
        <Avatar alt={title} variant="soft" color={state?.low_intake ? 'warning' : 'accent'}>
          <Avatar.Fallback>{state?.low_intake ? '!' : patient.code.slice(-2)}</Avatar.Fallback>
        </Avatar>
      </ListGroup.ItemPrefix>
      <ListGroup.ItemContent>
        <ListGroup.ItemTitle>{title}</ListGroup.ItemTitle>
        <ListGroup.ItemDescription>{tray ? `${trayText(tray)}${time}` : ' '}</ListGroup.ItemDescription>
      </ListGroup.ItemContent>
      <ListGroup.ItemSuffix>
        {pct !== undefined ? (
          <Chip size="sm" variant="soft" color={pct <= LOW_PERCENT ? 'warning' : 'default'}>
            {`${Math.round(pct)} %`}
          </Chip>
        ) : undefined}
      </ListGroup.ItemSuffix>
    </ListGroup.Item>
  );
}
