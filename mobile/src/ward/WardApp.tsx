import * as Haptics from 'expo-haptics';
import { Avatar, Button, Chip, ListGroup, Spinner, Typography } from 'heroui-native';
import { useCallback, useEffect, useState } from 'react';
import { Alert as NativeAlert, View } from 'react-native';

import { photoImageUrl, uploadAfterPhoto, uploadPlatePhoto, type Patient } from '../api';
import { Icon } from '../icons';
import { Notice, Page, TopBar } from '../layout';
import { formatTime, LOW_PERCENT } from '../nurse/intake';
import { NurseApp } from '../nurse/NurseApp';
import { MEALS } from '../nurse/TrayFlow';
import { capturePlatePhoto } from '../photo';
import { ScanScreen } from '../ScanScreen';
import { shortCode } from '../storage';
import { friendlyError } from '../text';
import { getPatients, type BedTray, type PatientState } from './api';
import { addRecent, loadRecent, removeRecent } from './recent';

// QUARANTINE (ward-beta): the nurse's recent patients, newest scan first. A patient is scanned
// once; after that the nurse switches by tapping the list instead of scanning again, and can hand
// out (Rozdat) or collect (Sebrat) the trays of everyone on the list in one walk.

type Screen = { name: 'list' } | { name: 'scan' } | { name: 'patient'; patient: Patient };
type Row = { patient: Patient; state: PatientState | null };

const POLL_MS = 3000;

export function WardApp({ onSwitchRole }: { onSwitchRole: () => void }) {
  const [rows, setRows] = useState<Row[] | undefined>(undefined); // undefined while loading
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [screen, setScreen] = useState<Screen>({ name: 'list' });
  const [round, setRound] = useState<string | null>(null); // progress line while a walk is running

  // Errors stay until the nurse starts something new or pulls to refresh; a reload never hides one.
  const reload = useCallback(async () => {
    const recent = await loadRecent();
    setRows((prev) => prev ?? recent.map((patient) => ({ patient, state: null })));
    try {
      const states = await getPatients(recent.map((p) => p.patient_id));
      const gone = states.filter((s) => !s.found).map((s) => s.patient_id);
      for (const id of gone) await removeRecent(id);
      setRows(recent.filter((p) => !gone.includes(p.patient_id)).map((patient, i) => ({ patient, state: states[i] ?? null })));
    } catch (e) {
      setRows(recent.map((patient) => ({ patient, state: null })));
      setError(friendlyError(e));
    }
  }, []);

  useEffect(() => {
    reload();
  }, [reload]);

  const list = rows ?? [];
  const pending = list.some((r) => r.state && ['reading', 'estimating'].includes(r.state.tray.state));

  // Tags and leftovers are read in the background: keep the list fresh until they are done.
  useEffect(() => {
    if (!pending || round || screen.name !== 'list') return;
    const timer = setTimeout(reload, POLL_MS);
    return () => clearTimeout(timer);
  }, [pending, round, screen.name, rows, reload]);

  const toServe = list.filter((r) => r.state && ['none', 'collected', 'failed', 'unmatched'].includes(r.state.tray.state));
  const toCollect = list.filter((r) => r.state?.tray.state === 'served' && r.state.tray.before_document_reference_id);

  // One walk along the list: the camera opens for each patient in turn, uploads run in the background.
  async function walk(kind: 'serve' | 'collect') {
    const todo = kind === 'serve' ? toServe : toCollect;
    setError(null);
    const uploads: Promise<unknown>[] = [];
    for (let i = 0; i < todo.length; i++) {
      const { patient, state } = todo[i];
      const who = `Pacient ${shortCode(patient.code)}`;
      const before = state?.tray.before_document_reference_id;
      setRound(`${kind === 'serve' ? 'Rozdávám' : 'Sbírám'} · ${who} (${i + 1}/${todo.length})`);
      const photo = await capturePlatePhoto(
        kind === 'collect' && before ? { ghostUri: photoImageUrl(before), title: `Sebrat · ${who}` } : { title: `Rozdat · ${who}` },
      ).catch(() => null);
      if (!photo) {
        if (i < todo.length - 1 && (await askSkip(who))) continue;
        break;
      }
      uploads.push(kind === 'collect' && before ? uploadAfterPhoto(before, photo) : uploadPlatePhoto(patient.patient_id, photo));
      Haptics.selectionAsync().catch(() => undefined);
    }
    setRound(uploads.length ? 'Nahrávám fotky…' : null);
    const failed = (await Promise.allSettled(uploads)).filter((r) => r.status === 'rejected').length;
    setRound(null);
    await reload();
    if (failed) setError(`${failed} ${failed === 1 ? 'fotku' : 'fotek'} se nepodařilo nahrát.`);
  }

  function back() {
    setScreen({ name: 'list' });
    reload();
  }

  if (screen.name === 'scan') {
    return (
      <ScanScreen
        title="Naskenujte náramek pacienta"
        hint="Stačí jednou. Pacient zůstane v seznamu a příště ho jen vyberete."
        onCancel={back}
        onPatient={async (p) => {
          await addRecent(p).catch(() => undefined);
          setScreen({ name: 'patient', patient: p });
        }}
      />
    );
  }

  if (screen.name === 'patient') {
    return <NurseApp initialPatient={screen.patient} onExit={back} onSwitchRole={onSwitchRole} />;
  }

  function rowMenu(patient: Patient) {
    NativeAlert.alert(`Pacient ${shortCode(patient.code)}`, undefined, [
      { text: 'Odebrat ze seznamu', style: 'destructive', onPress: () => removeRecent(patient.patient_id).then(reload) },
      { text: 'Zrušit', style: 'cancel' },
    ]);
  }

  const scanButton = (
    <Button variant="secondary" size="md" onPress={() => setScreen({ name: 'scan' })} accessibilityLabel="Naskenovat náramek">
      <Icon name="qr" />
      <Button.Label>Skenovat</Button.Label>
    </Button>
  );

  const footer = list.length ? (
    <>
      {round ? (
        <View className="flex-row items-center justify-center gap-2 py-3" accessibilityLiveRegion="polite">
          <Spinner size="sm" />
          <Typography weight="semibold">{round}</Typography>
        </View>
      ) : (
        <View className="flex-row gap-2">
          <Button size="lg" className="flex-1" onPress={() => walk('serve')} isDisabled={!toServe.length}>
            <Icon name="camera" tone="accent-foreground" />
            <Button.Label>Rozdat ({toServe.length})</Button.Label>
          </Button>
          <Button size="lg" variant="secondary" className="flex-1" onPress={() => walk('collect')} isDisabled={!toCollect.length}>
            <Icon name="check" />
            <Button.Label>Sebrat ({toCollect.length})</Button.Label>
          </Button>
        </View>
      )}
      <Button variant="ghost" size="sm" onPress={onSwitchRole}>
        Přepnout zobrazení
      </Button>
    </>
  ) : (
    <>
      <Button size="lg" onPress={() => setScreen({ name: 'scan' })}>
        <Icon name="qr" tone="accent-foreground" />
        <Button.Label>Naskenovat prvního pacienta</Button.Label>
      </Button>
      <Button variant="ghost" size="sm" onPress={onSwitchRole}>
        Přepnout zobrazení
      </Button>
    </>
  );

  return (
    <View className="flex-1 bg-background">
      <TopBar title="Pacienti · beta" right={list.length ? scanButton : undefined} />
      <Page
        footer={footer}
        refreshing={refreshing}
        onRefresh={async () => {
          setRefreshing(true);
          setError(null);
          await reload();
          setRefreshing(false);
        }}
      >
        {error && <Notice status="danger">{error}</Notice>}
        {rows === undefined && <Spinner />}
        {rows && !rows.length && (
          <Notice status="default">Naskenujte náramek. Pacient se uloží do seznamu a příště ho jen vyberete, bez dalšího skenu.</Notice>
        )}
        {list.length > 0 && (
          <ListGroup>
            {list.map((r) => (
              <PatientRow
                key={r.patient.patient_id}
                row={r}
                onPress={() => setScreen({ name: 'patient', patient: r.patient })}
                onLongPress={() => rowMenu(r.patient)}
              />
            ))}
          </ListGroup>
        )}
      </Page>
    </View>
  );
}

function askSkip(who: string): Promise<boolean> {
  return new Promise((resolve) => {
    NativeAlert.alert(
      `${who} bez fotky`,
      undefined,
      [
        { text: 'Přeskočit, další pacient', onPress: () => resolve(true) },
        { text: 'Ukončit', style: 'cancel', onPress: () => resolve(false) },
      ],
      { cancelable: true, onDismiss: () => resolve(false) },
    );
  });
}

function trayText(tray: BedTray): string {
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
      return `${meal} · rozdáno${tray.diet ? ` · dieta ${tray.diet}` : ''}`;
    case 'estimating':
      return `${meal} · odhaduji zbytky…`;
    case 'collected':
      return `${meal} · sebráno`;
  }
}

function PatientRow({ row, onPress, onLongPress }: { row: Row; onPress: () => void; onLongPress: () => void }) {
  const { patient, state } = row;
  const tray = state?.tray;
  const pct = tray?.eaten_percent;
  const lowMeal = pct !== undefined && pct <= LOW_PERCENT;
  const time = tray?.at ? formatTime(tray.at) : null;
  const code = shortCode(patient.code);
  return (
    <ListGroup.Item onPress={onPress} onLongPress={onLongPress} accessibilityLabel={`Pacient ${code}${state?.low_intake ? ', málo jí' : ''}`}>
      <ListGroup.ItemPrefix>
        <Avatar alt={`Pacient ${code}`} variant="soft" color={state?.low_intake ? 'warning' : 'accent'}>
          <Avatar.Fallback>{state?.low_intake ? '!' : code.slice(-2)}</Avatar.Fallback>
        </Avatar>
      </ListGroup.ItemPrefix>
      <ListGroup.ItemContent>
        <ListGroup.ItemTitle>{`Pacient ${code}`}</ListGroup.ItemTitle>
        <ListGroup.ItemDescription>
          {tray ? `${trayText(tray)}${time && tray.state !== 'none' ? ` · ${time}` : ''}` : 'Načítám…'}
        </ListGroup.ItemDescription>
      </ListGroup.ItemContent>
      <ListGroup.ItemSuffix>
        {pct !== undefined ? (
          <Chip size="sm" variant="soft" color={lowMeal ? 'warning' : 'success'}>
            {`${Math.round(pct)} %`}
          </Chip>
        ) : tray?.state === 'served' ? (
          <Chip size="sm" variant="soft" color="accent">
            Sebrat
          </Chip>
        ) : undefined}
      </ListGroup.ItemSuffix>
    </ListGroup.Item>
  );
}
