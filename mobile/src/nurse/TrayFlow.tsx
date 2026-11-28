import * as Haptics from 'expo-haptics';
import { Button, Card, Spinner, Typography } from 'heroui-native';
import { useCallback, useEffect, useState } from 'react';
import { Alert as NativeAlert, Image, Modal, Pressable, View } from 'react-native';

import {
  confirmLeftovers,
  getOpenTray,
  photoImageUrl,
  uploadAfterPhoto,
  uploadPlatePhoto,
  waitForLeftovers,
  waitForTray,
  type LeftoverResult,
  type Patient,
  type PhotoFile,
  type StoredPhoto,
  type TrayMatch,
} from '../api';
import { Icon } from '../icons';
import { Notice, Page, TopBar } from '../layout';
import { Mascot } from '../Mascot';
import { capturePlatePhoto, type CapturedPhoto } from '../photo';
import { shortCode } from '../storage';
import { dishName, friendlyError, shortDate, trayIssue } from '../text';
import { KJ_PER_KCAL } from './intake';
import { LeftoversReview } from './LeftoversReview';
import { PhotoPair } from './ReviewScreen';

export const MEALS: Record<string, string> = { Sn: 'Snídaně', Př: 'Přesnídávka', Ob: 'Oběd', Sv: 'Svačina', Ve: 'Večeře', V2: '2. večeře' };

// What was captured: a new tray (before photo) or the after photo of the patient's open tray.
export type TrayStart =
  | { kind: 'before'; photo: CapturedPhoto }
  | { kind: 'after'; photo: CapturedPhoto; beforeId: string; tray: TrayMatch };

type Intent = 'ask' | 'after' | 'before';

function askWhich(mealLabel: string): Promise<'after' | 'before' | null> {
  return new Promise((resolve) => {
    NativeAlert.alert(
      'Co fotíte?',
      undefined,
      [
        { text: `Po jídle · ${mealLabel}`, onPress: () => resolve('after') },
        { text: 'Nový podnos (před jídlem)', onPress: () => resolve('before') },
        { text: 'Zrušit', style: 'cancel', onPress: () => resolve(null) },
      ],
      { cancelable: true, onDismiss: () => resolve(null) },
    );
  });
}

// Opens the camera straight away. With a served tray waiting, `ask` lets the nurse choose
// between its after photo and a new tray instead of guessing for them.
export async function captureForPatient(patientId: string, intent: Intent = 'ask'): Promise<TrayStart | null> {
  const open = intent === 'before' ? null : await getOpenTray(patientId).catch(() => null);
  const waiting = open?.before_document_reference_id && open.tray?.result ? { beforeId: open.before_document_reference_id, tray: open.tray.result } : null;
  let kind: 'after' | 'before' = waiting ? 'after' : 'before';
  if (waiting && intent === 'ask') {
    const choice = await askWhich(MEALS[waiting.tray.tag.meal ?? ''] ?? 'jídlo');
    if (!choice) return null;
    kind = choice;
  }
  const photo = await capturePlatePhoto(
    kind === 'after' && waiting
      ? { ghostUri: photoImageUrl(waiting.beforeId), title: 'Foto po jídle' }
      : { title: 'Foto před jídlem' },
  );
  if (!photo) return null;
  return kind === 'after' && waiting ? { kind: 'after', photo, ...waiting } : { kind: 'before', photo };
}

type State =
  | { name: 'working'; label: string }
  | { name: 'tray'; tray: TrayMatch }
  | { name: 'review'; afterId: string; result: LeftoverResult; tray: TrayMatch }
  | { name: 'saved'; result: LeftoverResult; tray: TrayMatch }
  | { name: 'error'; message: string };

const success = () => Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => undefined);

type TrayFlowProps = {
  patient: Patient;
  start: TrayStart;
  onClose: () => void;
  uploadBefore?: (photo: PhotoFile) => Promise<StoredPhoto>; // default: the patient's photo upload
};

export function TrayFlow({ patient, start, onClose, uploadBefore }: TrayFlowProps) {
  const [current, setCurrent] = useState<TrayStart>(start);
  const [state, setState] = useState<State>({ name: 'working', label: '' });
  const [saving, setSaving] = useState(false);
  const [zoom, setZoom] = useState(false);

  const process = useCallback(
    async (s: TrayStart) => {
      try {
        if (s.kind === 'before') {
          setState({ name: 'working', label: 'Čtu štítek… první fotka může trvat až minutu' });
          const stored = await (uploadBefore ? uploadBefore(s.photo) : uploadPlatePhoto(patient.patient_id, s.photo));
          const result = await waitForTray(stored.document_reference_id);
          if (result.status === 'failed' || !result.result) throw new Error('Štítek se nepodařilo přečíst.');
          setState({ name: 'tray', tray: result.result });
          if (result.result.ok) success();
        } else {
          setState({ name: 'working', label: 'Odhaduji, kolik se snědlo…' });
          const stored = await uploadAfterPhoto(s.beforeId, s.photo);
          const result = await waitForLeftovers(stored.document_reference_id);
          if (result.status === 'failed' || !result.result) throw new Error('Odhad se nepodařil.');
          setState({ name: 'review', afterId: stored.document_reference_id, result: result.result, tray: s.tray });
        }
      } catch (e) {
        setState({ name: 'error', message: friendlyError(e) });
      }
    },
    [patient.patient_id, uploadBefore],
  );

  useEffect(() => {
    process(current);
    // Runs once per captured photo.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current]);

  async function retake() {
    const next = await captureForPatient(patient.patient_id, current.kind).catch(() => null);
    if (next) setCurrent(next);
  }

  async function confirm(afterId: string, tray: TrayMatch, fractionsLeft: number[]) {
    setSaving(true);
    try {
      const saved = await confirmLeftovers(afterId, fractionsLeft);
      if (!saved.result) throw new Error('Uložení se nepodařilo.');
      setState({ name: 'saved', result: saved.result, tray });
      success();
    } catch (e) {
      setState({ name: 'error', message: friendlyError(e) });
    } finally {
      setSaving(false);
    }
  }

  const isAfter = current.kind === 'after';
  const title = state.name === 'review' || state.name === 'saved' ? 'Kontrola' : isAfter ? 'Foto po jídle' : 'Foto před jídlem';
  const issue = state.name === 'tray' ? trayIssue(state.tray) : null;

  const retakeButton = (primary: boolean) => (
    <Button size={primary ? 'lg' : 'md'} variant={primary ? 'primary' : 'secondary'} onPress={retake}>
      <Icon name="camera" tone={primary ? 'accent-foreground' : 'foreground'} />
      <Button.Label>Vyfotit znovu</Button.Label>
    </Button>
  );

  let footer: React.ReactNode = null;
  if (state.name === 'saved' || (state.name === 'tray' && !issue)) {
    footer = (
      <Button size="lg" onPress={onClose}>
        Hotovo
      </Button>
    );
  } else if (state.name === 'tray' && issue) {
    footer = (
      <>
        {issue.retake && retakeButton(true)}
        <Button variant={issue.retake ? 'ghost' : 'primary'} size={issue.retake ? 'md' : 'lg'} onPress={onClose}>
          Zavřít
        </Button>
      </>
    );
  } else if (state.name === 'error') {
    footer = (
      <>
        <Button size="lg" onPress={() => process(current)}>
          Zkusit znovu
        </Button>
        {retakeButton(false)}
      </>
    );
  }

  return (
    <View className="flex-1 bg-background">
      <TopBar onBack={onClose} title={`${title} · ${shortCode(patient.code)}`} />
      <Page footer={footer}>
        {(state.name === 'review' || state.name === 'saved') && current.kind === 'after' && (
          <PhotoPair before={photoImageUrl(current.beforeId)} after={current.photo.previewUri} />
        )}
        {state.name !== 'review' && state.name !== 'saved' && (
          <Pressable onPress={() => setZoom(true)} accessibilityRole="imagebutton" accessibilityLabel="Zobrazit celou fotku">
            <Image source={{ uri: current.photo.previewUri }} className="h-64 w-full rounded-2xl bg-surface-secondary" />
          </Pressable>
        )}

        {state.name === 'working' && (
          <View className="flex-row items-center gap-3" accessibilityLiveRegion="polite">
            <Mascot mood="thinking" size={64} />
            <Typography color="muted" className="flex-1">
              {state.label}
            </Typography>
            <Spinner size="sm" />
          </View>
        )}

        {state.name === 'error' && <Notice status="danger">{state.message}</Notice>}
        {issue && <Notice status="warning">{issue.title}</Notice>}
        {state.name === 'tray' && state.tray.recipes.length > 0 && <TrayCard tray={state.tray} />}
        {state.name === 'tray' && !issue && <Notice status="success">Uloženo. Po jídle vyfoťte zbytky.</Notice>}

        {state.name === 'saved' && (
          <View className="items-center">
            <Mascot mood="happy" size={120} />
          </View>
        )}
        {(state.name === 'review' || state.name === 'saved') && (
          <LeftoversReview
            result={state.result}
            recipes={state.tray.recipes}
            busy={saving}
            onConfirm={state.name === 'review' ? (left) => confirm(state.afterId, state.tray, left) : undefined}
          />
        )}
      </Page>
      <Modal visible={zoom} animationType="fade" onRequestClose={() => setZoom(false)} transparent>
        <Pressable className="flex-1 items-center justify-center bg-black" onPress={() => setZoom(false)} accessibilityLabel="Zavřít fotku">
          <Image source={{ uri: current.photo.previewUri }} resizeMode="contain" className="h-full w-full" />
        </Pressable>
      </Modal>
    </View>
  );
}

function TrayCard({ tray }: { tray: TrayMatch }) {
  const { tag, totals } = tray;
  const fromPlate = tray.warnings.some((w) => /taken from plate/i.test(w));
  return (
    <Card>
      <Card.Body className="gap-1">
        <Card.Title>
          {MEALS[tag.meal ?? ''] ?? tag.meal ?? '?'} · dieta {tag.diet ?? '?'} · {shortDate(tag.date) || '?'}
        </Card.Title>
        {tray.recipes.map((r) => (
          <Typography key={`${r.meal}-${r.name}`} type="body-sm">
            {dishName(r.name)}
          </Typography>
        ))}
        <Card.Description>
          Podáno {Math.round((totals.energy_kj ?? 0) / KJ_PER_KCAL)} kcal · bílkoviny {Math.round(totals.protein_g ?? 0)} g
          {fromPlate ? ' · jídlo určeno podle talíře' : ''}
        </Card.Description>
      </Card.Body>
    </Card>
  );
}
