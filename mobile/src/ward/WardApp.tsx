import * as Haptics from 'expo-haptics';
import { Avatar, Button, Card, Chip, ListGroup, Spinner, Typography } from 'heroui-native';
import { useCallback, useEffect, useState } from 'react';
import { Alert as NativeAlert, View } from 'react-native';

import { photoImageUrl, uploadAfterPhoto, type Patient } from '../api';
import { Icon } from '../icons';
import { Notice, Page, TopBar } from '../layout';
import { LOW_PERCENT } from '../nurse/intake';
import { NurseApp } from '../nurse/NurseApp';
import { MEALS } from '../nurse/TrayFlow';
import { capturePlatePhoto } from '../photo';
import { ScanScreen } from '../ScanScreen';
import { shortCode } from '../storage';
import { friendlyError } from '../text';
import { assignBed, createDemoWard, freeBed, getBoard, uploadBedPhoto, type Bed, type Board, type BedTray } from './api';

// QUARANTINE (ward-beta): the ward as rooms and beds. A bed is the address: the wristband is
// scanned once to put a patient in a bed; trays are then handed out and collected bed by bed in
// one walk ("Rozdat" / "Sebrat") without scanning anyone again. Tapping a bed opens the usual
// nurse view for that patient.

type View_ = { name: 'board' } | { name: 'scan'; bed: Bed } | { name: 'patient'; bed: Bed; patient: Patient };

const POLL_MS = 3000;

export function WardApp({ onSwitchRole }: { onSwitchRole: () => void }) {
  const [board, setBoard] = useState<Board | null | undefined>(undefined); // undefined = loading, null = no ward yet
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [view, setView] = useState<View_>({ name: 'board' });
  const [round, setRound] = useState<string | null>(null); // progress line while a walk is running

  // Errors stay until the nurse starts something new or pulls to refresh; a reload never hides one.
  const reload = useCallback(async () => {
    try {
      setBoard(await getBoard());
    } catch (e) {
      setError(friendlyError(e));
    }
  }, []);

  useEffect(() => {
    reload();
  }, [reload]);

  const beds = (board?.rooms ?? []).flatMap((r) => r.beds);
  const occupied = beds.filter((b) => b.occupant);
  const pending = occupied.some((b) => ['reading', 'estimating'].includes(b.occupant!.tray.state));

  // Tags and leftovers are read in the background: keep the board fresh until they are done.
  useEffect(() => {
    if (!pending || round || view.name !== 'board') return;
    const timer = setTimeout(reload, POLL_MS);
    return () => clearTimeout(timer);
  }, [pending, round, view.name, board, reload]);

  const toServe = occupied.filter((b) => ['none', 'collected', 'failed', 'unmatched'].includes(b.occupant!.tray.state));
  const toCollect = occupied.filter((b) => b.occupant!.tray.state === 'served' && b.occupant!.tray.before_document_reference_id);

  // One walk along the beds: the camera opens for each in turn, uploads run in the background.
  async function walk(kind: 'serve' | 'collect') {
    const list = kind === 'serve' ? toServe : toCollect;
    setError(null);
    const uploads: Promise<unknown>[] = [];
    for (let i = 0; i < list.length; i++) {
      const bed = list[i];
      const before = bed.occupant!.tray.before_document_reference_id;
      setRound(`${kind === 'serve' ? 'Rozdávám' : 'Sbírám'} · ${bed.short} (${i + 1}/${list.length})`);
      const photo = await capturePlatePhoto(
        kind === 'collect' && before
          ? { ghostUri: photoImageUrl(before), title: `Sebrat · ${bed.short}` }
          : { title: `Rozdat · ${bed.short}` },
      ).catch(() => null);
      if (!photo) {
        if (i < list.length - 1 && (await askSkip(bed.short))) continue;
        break;
      }
      uploads.push(kind === 'collect' && before ? uploadAfterPhoto(before, photo) : uploadBedPhoto(bed.bed_code, photo));
      Haptics.selectionAsync().catch(() => undefined);
    }
    setRound(uploads.length ? 'Nahrávám fotky…' : null);
    const failed = (await Promise.allSettled(uploads)).filter((r) => r.status === 'rejected').length;
    setRound(null);
    await reload();
    if (failed) setError(`${failed} ${failed === 1 ? 'fotku' : 'fotek'} se nepodařilo nahrát.`);
  }

  if (view.name === 'scan') {
    const bed = view.bed;
    return (
      <ScanScreen
        title={`Náramek pacienta · lůžko ${bed.short}`}
        hint="Naskenujte náramek jednou, při příjmu nebo přeložení. U jídel už stačí lůžko."
        onCancel={() => setView({ name: 'board' })}
        onPatient={async (p) => {
          setError(null);
          let failed: string | null = null;
          try {
            await assignBed(bed.bed_code, p.patient_id);
          } catch (e) {
            failed = friendlyError(e);
          }
          setView({ name: 'board' });
          await reload();
          if (failed) setError(failed);
        }}
      />
    );
  }

  if (view.name === 'patient') {
    const bed = view.bed;
    return (
      <NurseApp
        initialPatient={view.patient}
        title={bed.short}
        onExit={() => {
          setView({ name: 'board' });
          reload();
        }}
        uploadBefore={(photo) => uploadBedPhoto(bed.bed_code, photo)}
        onSwitchRole={onSwitchRole}
      />
    );
  }

  function openBed(bed: Bed) {
    if (!bed.occupant) return setView({ name: 'scan', bed });
    setView({ name: 'patient', bed, patient: { patient_id: bed.occupant.patient_id, code: bed.occupant.code ?? bed.occupant.patient_id } });
  }

  function bedMenu(bed: Bed) {
    if (!bed.occupant) return;
    NativeAlert.alert(`Lůžko ${bed.short}`, undefined, [
      { text: 'Jiný pacient (naskenovat)', onPress: () => setView({ name: 'scan', bed }) },
      {
        text: 'Uvolnit lůžko',
        style: 'destructive',
        onPress: () => freeBed(bed.bed_code).then(reload, (e) => setError(friendlyError(e))),
      },
      { text: 'Zrušit', style: 'cancel' },
    ]);
  }

  const footer = board ? (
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
  ) : undefined;

  return (
    <View className="flex-1 bg-background">
      <TopBar title={board ? `${board.name} · beta` : 'Oddělení · beta'} />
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
        {board === undefined && !error && <Spinner />}
        {board === null && (
          <Card>
            <Card.Body className="gap-2">
              <Card.Title>Oddělení zatím není založené</Card.Title>
              <Card.Description>Demo: pokoje 11 až 14, dvě nebo tři lůžka. Pacienty na lůžka přiřadíte skenem náramku.</Card.Description>
            </Card.Body>
            <Card.Footer>
              <Button onPress={() => createDemoWard().then(reload, (e) => setError(friendlyError(e)))}>Založit demo oddělení</Button>
            </Card.Footer>
          </Card>
        )}
        {board && !occupied.length && (
          <Notice status="default">Klepněte na lůžko a naskenujte náramek pacienta, který na něm leží.</Notice>
        )}
        {board?.rooms.map((room) => (
          <View key={room.code} className="gap-2">
            <Typography type="body-sm" weight="semibold" color="muted" className="px-1 pt-1">
              {room.name}
            </Typography>
            <ListGroup>
              {room.beds.map((bed) => (
                <BedRow key={bed.bed_code} bed={bed} onPress={() => openBed(bed)} onLongPress={() => bedMenu(bed)} />
              ))}
            </ListGroup>
          </View>
        ))}
      </Page>
    </View>
  );
}

function askSkip(short: string): Promise<boolean> {
  return new Promise((resolve) => {
    NativeAlert.alert(`Lůžko ${short} bez fotky`, undefined, [
      { text: 'Přeskočit, další lůžko', onPress: () => resolve(true) },
      { text: 'Ukončit', style: 'cancel', onPress: () => resolve(false) },
    ], { cancelable: true, onDismiss: () => resolve(false) });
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

function BedRow({ bed, onPress, onLongPress }: { bed: Bed; onPress: () => void; onLongPress: () => void }) {
  const o = bed.occupant;
  const pct = o?.tray.eaten_percent;
  const low = pct !== undefined && pct <= LOW_PERCENT;
  return (
    <ListGroup.Item onPress={onPress} onLongPress={onLongPress} accessibilityLabel={`Lůžko ${bed.short}${o ? '' : ', volné'}`}>
      <ListGroup.ItemPrefix>
        <Avatar alt={`Lůžko ${bed.short}`} variant="soft" color={o ? 'accent' : 'default'}>
          <Avatar.Fallback>{bed.short}</Avatar.Fallback>
        </Avatar>
      </ListGroup.ItemPrefix>
      <ListGroup.ItemContent>
        <ListGroup.ItemTitle>{o ? `Pacient ${shortCode(o.code ?? o.patient_id)}` : 'Volné lůžko'}</ListGroup.ItemTitle>
        <ListGroup.ItemDescription>{o ? trayText(o.tray) : 'Klepněte a naskenujte náramek'}</ListGroup.ItemDescription>
      </ListGroup.ItemContent>
      <ListGroup.ItemSuffix>
        {pct !== undefined ? (
          <Chip size="sm" variant="soft" color={low ? 'warning' : 'success'}>
            {`${Math.round(pct)} %`}
          </Chip>
        ) : o?.tray.state === 'served' ? (
          <Chip size="sm" variant="soft" color="accent">
            Sebrat
          </Chip>
        ) : !o ? (
          <Icon name="qr" tone="muted" />
        ) : undefined}
      </ListGroup.ItemSuffix>
    </ListGroup.Item>
  );
}
