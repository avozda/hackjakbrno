import { Avatar, Button, Chip, ListGroup, Spinner } from 'heroui-native';
import { useCallback, useEffect, useState } from 'react';
import { Alert as NativeAlert, View } from 'react-native';

import { getPatientStates, type Patient, type PatientState, type TrayState } from '../api';
import { Icon } from '../icons';
import { Notice, Page, TopBar } from '../layout';
import { removeRecentPatients, shortCode } from '../storage';
import { friendlyError } from '../text';
import { formatTime, LOW_PERCENT } from './intake';
import { MEALS } from './TrayFlow';

// Nurse home once someone has been scanned: the patients from this phone, last opened first,
// with their newest tray. Tap to switch patient, scan only for a new one.

type Row = { patient: Patient; state: PatientState | null };

const POLL_MS = 3000;

type Props = {
  recent: Patient[];
  onOpen: (patient: Patient) => void;
  onScan: () => void;
  onRecentChange: (list: Patient[]) => void;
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

  const rows: Row[] = recent.map((patient) => ({ patient, state: states[patient.patient_id] ?? null }));
  const pending = rows.some((r) => r.state && ['reading', 'estimating'].includes(r.state.tray.state));

  // Tags and leftovers are read in the background: keep the list fresh until they are done.
  useEffect(() => {
    if (!pending) return;
    const timer = setTimeout(reload, POLL_MS);
    return () => clearTimeout(timer);
  }, [pending, states, reload]);

  function menu(patient: Patient) {
    NativeAlert.alert(`Pacient ${shortCode(patient.code)}`, undefined, [
      { text: 'Odebrat ze seznamu', style: 'destructive', onPress: () => removeRecentPatients([patient.patient_id]).then(onRecentChange) },
      { text: 'Zrušit', style: 'cancel' },
    ]);
  }

  return (
    <View className="flex-1 bg-background">
      <TopBar title="Pacienti" />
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
              <Button.Label>Naskenovat nového pacienta</Button.Label>
            </Button>
            <Button variant="ghost" size="sm" onPress={onSwitchRole}>
              Přepnout zobrazení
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
  const meal = MEALS[tray.meal ?? ''] ?? 'Podnos';
  switch (tray.state) {
    case 'none':
      return 'Zatím bez podnosu';
    case 'reading':
      return 'Čtu štítek…';
    case 'failed':
      return 'Štítek se nepřečetl, vyfoťte znovu';
    case 'unmatched':
      return 'Jídlo se nenašlo v jídelníčku, vyfoťte znovu';
    case 'served':
      return `${meal} · čeká na foto po jídle`;
    case 'estimating':
      return `${meal} · odhaduji zbytky…`;
    case 'collected':
      return `${meal} · snědeno`;
  }
}

function PatientRow({ row, onPress, onLongPress }: { row: Row; onPress: () => void; onLongPress: () => void }) {
  const { patient, state } = row;
  const tray = state?.tray;
  const pct = tray?.eaten_percent;
  const time = tray?.at && tray.state !== 'none' ? ` · ${formatTime(tray.at)}` : '';
  const code = shortCode(patient.code);
  return (
    <ListGroup.Item onPress={onPress} onLongPress={onLongPress} accessibilityLabel={`Pacient ${code}${state?.low_intake ? ', málo jí' : ''}`}>
      <ListGroup.ItemPrefix>
        <Avatar alt={`Pacient ${code}`} variant="soft" color={state?.low_intake ? 'warning' : 'accent'}>
          <Avatar.Fallback>{state?.low_intake ? '!' : patient.code.slice(-2)}</Avatar.Fallback>
        </Avatar>
      </ListGroup.ItemPrefix>
      <ListGroup.ItemContent>
        <ListGroup.ItemTitle>{`Pacient ${code}`}</ListGroup.ItemTitle>
        <ListGroup.ItemDescription>{tray ? `${trayText(tray)}${time}` : ' '}</ListGroup.ItemDescription>
      </ListGroup.ItemContent>
      <ListGroup.ItemSuffix>
        {pct !== undefined ? (
          <Chip size="sm" variant="soft" color={pct <= LOW_PERCENT ? 'warning' : 'success'}>
            {`${Math.round(pct)} %`}
          </Chip>
        ) : undefined}
      </ListGroup.ItemSuffix>
    </ListGroup.Item>
  );
}
