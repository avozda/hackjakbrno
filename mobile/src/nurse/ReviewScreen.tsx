import * as Haptics from 'expo-haptics';
import { Alert, Button, Typography } from 'heroui-native';
import { useEffect, useRef, useState } from 'react';
import { Image, Modal, Pressable, View, type ScrollViewInstance } from 'react-native';

import { confirmLeftovers, getLeftovers, getTrayStatus, photoImageUrl, type LeftoverResult, type Patient, type Recipe } from '../api';
import { t } from '../i18n';
import { Icon } from '../icons';
import { Notice, Page, TopBar } from '../layout';
import { MascotLoading } from '../Mascot';
import { shortCode } from '../storage';
import { friendlyError } from '../text';
import { ConfirmFooter, LeftoversReview, type ReviewHandle } from './LeftoversReview';
import { MacroCard } from './MacroCard';

// `readOnly`: a confirmed meal opened as a detail (photos, grams, nutrients), nothing to confirm.
export type ReviewTarget = { beforeId: string; afterId: string; readOnly?: boolean; title?: string };

// 'after': photograph the after photo again; 'discard': the before photo was the wrong meal and can't
// be retaken after eating, so the whole meal is dropped.
export type Retake = (which: 'discard' | 'after', beforeId: string, afterId: string) => void;

// What was just confirmed, for the "saved" toast (with a way back into the review).
export type Saved = { beforeId: string; afterId: string; title?: string; percent: number | null };

// Opens an existing estimate (e.g. photos the patient sent) so the nurse can confirm or
// correct it in grams. Confirming closes the screen; onClose gets what was saved.
type Props = { patient: Patient; target: ReviewTarget; onClose: (saved?: Saved) => void; onRetake?: Retake };

export function ReviewScreen({ patient, target, onClose, onRetake }: Props) {
  const [data, setData] = useState<{ result: LeftoverResult; recipes: Recipe[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [unsure, setUnsure] = useState(0);
  const [sameTray, setSameTray] = useState(false); // the nurse says it is the same tray after all
  const review = useRef<ReviewHandle>(null);
  const scroll = useRef<ScrollViewInstance>(null);

  useEffect(() => {
    Promise.all([getLeftovers(target.afterId), getTrayStatus(target.beforeId)])
      .then(([left, tray]) => {
        if (!left.result || !tray.result) throw new Error(t('review.unavailable'));
        setData({ result: left.result, recipes: tray.result.recipes });
      })
      .catch((e) => setError(friendlyError(e)));
  }, [target.afterId, target.beforeId]);

  async function confirm() {
    if (!data || !review.current) return;
    setSaving(true);
    try {
      const res = await confirmLeftovers(target.afterId, review.current.values());
      if (!res.result) throw new Error(t('error.saveFailed'));
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => undefined);
      onClose({ beforeId: target.beforeId, afterId: target.afterId, title: target.title, percent: res.result.intake.percent_eaten?.energy ?? null });
    } catch (e) {
      setError(friendlyError(e));
      setSaving(false);
    }
  }

  function checkNext() {
    const y = review.current?.checkNext();
    if (y != null) scroll.current?.scrollTo({ y: Math.max(0, y - 12), animated: true });
  }

  const editable = !!data && !target.readOnly;
  const trayQuestion = editable && data.result.same_tray === false && !sameTray && !!onRetake;

  return (
    <View className="flex-1 bg-background">
      <TopBar onBack={() => onClose()} title={target.title ?? `${target.readOnly ? t('review.detail') : t('tray.review')} · ${shortCode(patient.code)}`} />
      <Page scrollRef={scroll} footer={editable && !trayQuestion ? <ConfirmFooter unsure={unsure} busy={saving} onCheck={checkNext} onConfirm={confirm} onDecline={onRetake ? () => onRetake('discard', target.beforeId, target.afterId) : undefined} /> : undefined}>
        <PhotoPair before={photoImageUrl(target.beforeId)} after={photoImageUrl(target.afterId)} />
        {error && <Notice status="danger">{error}</Notice>}
        {!data && !error && <MascotLoading fill={false} />}
        {trayQuestion && onRetake && (
          <DifferentTray onRetake={(which) => onRetake(which, target.beforeId, target.afterId)} onSame={() => setSameTray(true)} />
        )}
        {data && (
          <LeftoversReview
            result={data.result}
            recipes={data.recipes}
            editable={editable}
            hideTotals={!editable}
            summary={!editable ? <MacroCard intake={data.result.intake} /> : undefined}
            handle={review}
            onUnsureChange={setUnsure}
          />
        )}
      </Page>
    </View>
  );
}

// The model thinks the two photos show different trays (e.g. the wrong meal photographed). The
// nurse has to pick what's true before the estimate can be confirmed: retake the after photo, keep
// it (the model can be wrong), or drop the meal when the before photo was the wrong one.
export function DifferentTray({ onRetake, onSame }: { onRetake: (which: 'discard' | 'after') => void; onSame: () => void }) {
  return (
    <View className="gap-2">
      <Alert status="warning" className="border border-warning/40 bg-warning/20">
        <Alert.Indicator />
        <Alert.Content>
          <Alert.Title>{t('review.differentTray')}</Alert.Title>
          <Alert.Description>{t('review.differentTrayHint')}</Alert.Description>
        </Alert.Content>
      </Alert>
      <Button onPress={() => onRetake('after')}>
        <Icon name="camera" tone="accent-foreground" />
        <Button.Label>{t('review.retakeAfter')}</Button.Label>
      </Button>
      <Button variant="secondary" onPress={onSame}>
        {t('review.sameTray')}
      </Button>
      <Button variant="ghost" onPress={() => onRetake('discard')}>
        {t('review.discardMeal')}
      </Button>
    </View>
  );
}

// Before / after tray photos side by side; tap one to see it full screen.
export function PhotoPair({ before, after }: { before: string; after: string }) {
  const [zoom, setZoom] = useState<string | null>(null);
  const photos = [
    { uri: before, label: t('common.photoBefore'), short: t('common.beforeShort') },
    { uri: after, label: t('common.photoAfter'), short: t('common.afterShort') },
  ];
  return (
    <View className="flex-row gap-2">
      {photos.map((p) => (
        <Pressable key={p.label} className="flex-1" onPress={() => setZoom(p.uri)} accessibilityRole="imagebutton" accessibilityLabel={p.label}>
          <Image source={{ uri: p.uri }} className="h-32 w-full rounded-xl bg-surface-secondary" />
          <Typography type="body-xs" color="muted" align="center" className="pt-1">
            {p.short}
          </Typography>
        </Pressable>
      ))}
      <Modal visible={!!zoom} animationType="fade" onRequestClose={() => setZoom(null)} transparent>
        <Pressable className="flex-1 items-center justify-center bg-black" onPress={() => setZoom(null)} accessibilityLabel={t('common.closePhoto')}>
          {zoom && <Image source={{ uri: zoom }} resizeMode="contain" className="h-full w-full" />}
        </Pressable>
      </Modal>
    </View>
  );
}
