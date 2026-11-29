import * as Haptics from 'expo-haptics';
import { Button, Card, Typography } from 'heroui-native';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Image, Modal, Pressable, View, type ScrollViewInstance } from 'react-native';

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
  type TrayMatch,
} from '../api';
import { choose } from '../ChoiceDialog';
import { t, type StringKey } from '../i18n';
import { Icon } from '../icons';
import { Notice, Page, TopBar } from '../layout';
import { Mascot } from '../Mascot';
import { capturePlatePhoto, type CapturedPhoto } from '../photo';
import { shortCode } from '../storage';
import { dishName, friendlyError, shortDate, trayIssue } from '../text';
import { KJ_PER_KCAL } from './intake';
import { ConfirmFooter, LeftoversReview, type ReviewHandle } from './LeftoversReview';
import { DifferentTray, PhotoPair, type Retake, type Saved } from './ReviewScreen';

const MEAL_CODES = ['Sn', 'Př', 'Ob', 'Sv', 'Ve', 'V2'];

// The tag's meal code ('Ob') as a name ('Oběd' / 'Lunch'); null for an unknown code.
export const mealName = (code: string | null | undefined): string | null =>
  code && MEAL_CODES.includes(code) ? t(`meal.${code}` as StringKey) : null;

// What was captured: a new tray (before photo) or the after photo of the patient's open tray.
export type TrayStart =
  | { kind: 'before'; photo: CapturedPhoto }
  | { kind: 'after'; photo: CapturedPhoto; beforeId: string; tray: TrayMatch };

type Intent = 'ask' | 'after' | 'before';

// Which photo: the waiting tray's after photo (shown with its before photo, so the nurse matches
// it to the tray in front of her) or a new tray.
function askWhich(mealLabel: string, beforeId: string): Promise<'after' | 'before' | null> {
  return choose(t('tray.askTitle'), [
    { value: 'after' as const, label: t('tray.askAfter', { meal: mealLabel }), description: t('tray.askAfterHint'), image: photoImageUrl(beforeId), tone: 'primary' },
    { value: 'before' as const, label: t('tray.askNew'), description: t('tray.askNewHint'), image: require('../../assets/guide/tray-lunch.jpg') },
  ]);
}

// Opens the camera straight away. With a served tray waiting, `ask` lets the nurse choose
// between its after photo and a new tray instead of guessing for them.
export async function captureForPatient(patientId: string, intent: Intent = 'ask'): Promise<TrayStart | null> {
  const open = intent === 'before' ? null : await getOpenTray(patientId).catch(() => null);
  const waiting = open?.before_document_reference_id && open.tray?.result ? { beforeId: open.before_document_reference_id, tray: open.tray.result } : null;
  let kind: 'after' | 'before' = waiting ? 'after' : 'before';
  if (waiting && intent === 'ask') {
    const choice = await askWhich(mealName(waiting.tray.tag.meal) ?? t('common.mealLower'), waiting.beforeId);
    if (!choice) return null;
    kind = choice;
  }
  const photo = await capturePlatePhoto(
    kind === 'after' && waiting
      ? { ghostUri: photoImageUrl(waiting.beforeId), title: t('common.photoAfter') }
      : { title: t('common.photoBefore') },
  );
  if (!photo) return null;
  return kind === 'after' && waiting ? { kind: 'after', photo, ...waiting } : { kind: 'before', photo };
}

type State =
  | { name: 'working'; label: string; canLeave?: boolean } // canLeave: uploaded, the server finishes on its own
  | { name: 'tray'; tray: TrayMatch }
  | { name: 'review'; afterId: string; result: LeftoverResult; tray: TrayMatch }
  | { name: 'error'; message: string };

const success = () => Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => undefined);

// Confirming the estimate closes the flow; onClose gets what was saved (for the toast).
// onLeave: the nurse moves on while the server works; the flow stops polling.
type TrayFlowProps = { patient: Patient; start: TrayStart; onClose: (saved?: Saved) => void; onLeave?: () => void; onRetake?: Retake };

export function TrayFlow({ patient, start, onClose, onLeave, onRetake }: TrayFlowProps) {
  const alive = useRef(true);
  useEffect(
    () => () => {
      alive.current = false;
    },
    [],
  );
  const stopped = () => !alive.current;
  const [current, setCurrent] = useState<TrayStart>(start);
  const [state, setState] = useState<State>({ name: 'working', label: '' });
  const [saving, setSaving] = useState(false);
  const [zoom, setZoom] = useState(false);
  const [unsure, setUnsure] = useState(0);
  const [sameTray, setSameTray] = useState(false); // the nurse says it is the same tray after all
  const review = useRef<ReviewHandle>(null);
  const scroll = useRef<ScrollViewInstance>(null);

  const process = useCallback(
    async (s: TrayStart) => {
      try {
        if (s.kind === 'before') {
          setState({ name: 'working', label: t('tray.uploading') });
          const stored = await uploadPlatePhoto(patient.patient_id, s.photo);
          setState({ name: 'working', label: t('tray.reading'), canLeave: true });
          const result = await waitForTray(stored.document_reference_id, undefined, { stopped });
          if (result.status === 'failed' || !result.result) throw new Error(t('tray.readFailed'));
          setState({ name: 'tray', tray: result.result });
          if (result.result.ok) success();
        } else {
          setState({ name: 'working', label: t('tray.uploading') });
          const stored = await uploadAfterPhoto(s.beforeId, s.photo);
          setState({ name: 'working', label: t('tray.estimating'), canLeave: true });
          const result = await waitForLeftovers(stored.document_reference_id, { stopped });
          if (result.status === 'failed' || !result.result) throw new Error(t('tray.estimateFailed'));
          setState({ name: 'review', afterId: stored.document_reference_id, result: result.result, tray: s.tray });
        }
      } catch (e) {
        if (alive.current) setState({ name: 'error', message: friendlyError(e) });
      }
    },
    [patient.patient_id],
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

  async function confirm(afterId: string, tray: TrayMatch) {
    if (!review.current || current.kind !== 'after') return;
    setSaving(true);
    try {
      const saved = await confirmLeftovers(afterId, review.current.values());
      if (!saved.result) throw new Error(t('error.saveFailed'));
      success();
      onClose({ beforeId: current.beforeId, afterId, title: mealName(tray.tag.meal) ?? undefined, percent: saved.result.intake.percent_eaten?.energy ?? null });
    } catch (e) {
      setState({ name: 'error', message: friendlyError(e) });
      setSaving(false);
    }
  }

  function checkNext() {
    const y = review.current?.checkNext();
    if (y != null) scroll.current?.scrollTo({ y: Math.max(0, y - 12), animated: true });
  }

  const isAfter = current.kind === 'after';
  const title = state.name === 'review' ? t('tray.review') : isAfter ? t('common.photoAfter') : t('common.photoBefore');
  const issue = state.name === 'tray' ? trayIssue(state.tray) : null;

  const retakeButton = (primary: boolean) => (
    <Button size={primary ? 'lg' : 'md'} variant={primary ? 'primary' : 'secondary'} onPress={retake}>
      <Icon name="camera" tone={primary ? 'accent-foreground' : 'foreground'} />
      <Button.Label>{t('common.retake')}</Button.Label>
    </Button>
  );

  let footer: React.ReactNode = null;
  const trayQuestion = state.name === 'review' && current.kind === 'after' && state.result.same_tray === false && !sameTray && !!onRetake;
  if (state.name === 'review' && !trayQuestion) {
    const { afterId, tray } = state;
    const beforeId = current.kind === 'after' ? current.beforeId : null;
    footer = (
      <ConfirmFooter
        unsure={unsure}
        busy={saving}
        onCheck={checkNext}
        onConfirm={() => confirm(afterId, tray)}
        onDecline={onRetake && beforeId ? () => onRetake('discard', beforeId, afterId) : undefined}
      />
    );
  } else if (state.name === 'tray' && !issue) {
    // The tag is read and stored; the nurse only says whether it matches the paper tag.
    footer = (
      <>
        <Button size="lg" onPress={() => onClose()}>
          {t('tray.looksRight')}
        </Button>
        {retakeButton(false)}
      </>
    );
  } else if (state.name === 'tray' && issue) {
    footer = (
      <>
        {issue.retake && retakeButton(true)}
        <Button variant={issue.retake ? 'ghost' : 'primary'} size={issue.retake ? 'md' : 'lg'} onPress={() => onClose()}>
          {t('common.close')}
        </Button>
      </>
    );
  } else if (state.name === 'working' && state.canLeave) {
    // Reading the tag or estimating can take a while; the nurse doesn't have to wait for it.
    footer = (
      <Button variant="secondary" onPress={() => (onLeave ?? onClose)()}>
        {t('tray.continueNext')}
      </Button>
    );
  } else if (state.name === 'error') {
    footer = (
      <>
        <Button size="lg" onPress={() => process(current)}>
          {t('common.tryAgain')}
        </Button>
        {retakeButton(false)}
      </>
    );
  }

  return (
    <View className="flex-1 bg-background">
      <TopBar onBack={() => onClose()} title={`${title} · ${shortCode(patient.code)}`} />
      <Page footer={footer} scrollRef={scroll}>
        {state.name === 'review' && current.kind === 'after' && (
          <PhotoPair before={photoImageUrl(current.beforeId)} after={current.photo.previewUri} />
        )}
        {state.name !== 'review' && (
          <Pressable onPress={() => setZoom(true)} accessibilityRole="imagebutton" accessibilityLabel={t('tray.showPhoto')}>
            <Image source={{ uri: current.photo.previewUri }} className="h-64 w-full rounded-2xl bg-surface-secondary" />
          </Pressable>
        )}

        {state.name === 'working' && (
          <View className="flex-row items-center gap-3" accessibilityLiveRegion="polite">
            <Mascot mood="thinking" size={64} />
            <View className="flex-1 gap-0.5">
              <Typography>{state.label}</Typography>
              {state.canLeave && (
                <Typography type="body-sm" color="muted">
                  {t('tray.leaveHint')}
                </Typography>
              )}
            </View>
          </View>
        )}

        {state.name === 'error' && <Notice status="danger">{state.message}</Notice>}
        {issue && <Notice status="warning">{issue.title}</Notice>}
        {state.name === 'tray' && state.tray.recipes.length > 0 && <TrayCard tray={state.tray} />}

        {trayQuestion && state.name === 'review' && current.kind === 'after' && onRetake && (
          <DifferentTray onRetake={(which) => onRetake(which, current.beforeId, state.afterId)} onSame={() => setSameTray(true)} />
        )}
        {state.name === 'review' && (
          <LeftoversReview result={state.result} recipes={state.tray.recipes} editable handle={review} onUnsureChange={setUnsure} />
        )}
      </Page>
      <Modal visible={zoom} animationType="fade" onRequestClose={() => setZoom(false)} transparent>
        <Pressable className="flex-1 items-center justify-center bg-black" onPress={() => setZoom(false)} accessibilityLabel={t('common.closePhoto')}>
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
        <Card.Description>{t('tray.checkTag')}</Card.Description>
        <Typography type="h4" weight="bold">
          {t('tray.cardTitle', { meal: mealName(tag.meal) ?? tag.meal ?? '?', diet: tag.diet ?? '?', date: shortDate(tag.date) || '?' })}
        </Typography>
        {tray.recipes.map((r) => (
          <Typography key={`${r.meal}-${r.name}`} type="body-sm">
            {dishName(r.name)}
          </Typography>
        ))}
        <Card.Description>
          {t('tray.served', { kcal: Math.round((totals.energy_kj ?? 0) / KJ_PER_KCAL), protein: Math.round(totals.protein_g ?? 0) })}
          {fromPlate ? ` · ${t('tray.fromPlate')}` : ''}
        </Card.Description>
      </Card.Body>
    </Card>
  );
}
