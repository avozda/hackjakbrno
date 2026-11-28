import * as Haptics from 'expo-haptics';
import { Button, Typography } from 'heroui-native';
import { useEffect, useState } from 'react';
import { Image, Modal, Pressable, View } from 'react-native';

import { confirmLeftovers, getLeftovers, getTrayStatus, photoImageUrl, type LeftoverResult, type Patient, type Recipe } from '../api';
import { t } from '../i18n';
import { Notice, Page, TopBar } from '../layout';
import { Mascot, MascotLoading } from '../Mascot';
import { shortCode } from '../storage';
import { friendlyError } from '../text';
import { LeftoversReview } from './LeftoversReview';
import { MacroCard } from './MacroCard';

// `readOnly`: a confirmed meal opened as a detail (photos, grams, nutrients), nothing to confirm.
export type ReviewTarget = { beforeId: string; afterId: string; readOnly?: boolean; title?: string };

// Opens an existing estimate (e.g. photos the patient sent) so the nurse can confirm or
// correct it in grams.
export function ReviewScreen({ patient, target, onClose }: { patient: Patient; target: ReviewTarget; onClose: () => void }) {
  const [data, setData] = useState<{ result: LeftoverResult; recipes: Recipe[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    Promise.all([getLeftovers(target.afterId), getTrayStatus(target.beforeId)])
      .then(([left, tray]) => {
        if (!left.result || !tray.result) throw new Error(t('review.unavailable'));
        setData({ result: left.result, recipes: tray.result.recipes });
      })
      .catch((e) => setError(friendlyError(e)));
  }, [target.afterId, target.beforeId]);

  async function confirm(fractionsLeft: number[]) {
    if (!data) return;
    setSaving(true);
    try {
      const res = await confirmLeftovers(target.afterId, fractionsLeft);
      if (!res.result) throw new Error(t('error.saveFailed'));
      setData({ ...data, result: res.result });
      setSaved(true);
      setError(null);
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => undefined);
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <View className="flex-1 bg-background">
      <TopBar onBack={onClose} title={target.title ?? `${target.readOnly ? t('review.detail') : t('tray.review')} · ${shortCode(patient.code)}`} />
      <Page footer={saved ? <Button size="lg" onPress={onClose}>{t('common.done')}</Button> : undefined}>
        <PhotoPair before={photoImageUrl(target.beforeId)} after={photoImageUrl(target.afterId)} />
        {error && <Notice status="danger">{error}</Notice>}
        {!data && !error && <MascotLoading fill={false} />}
        {saved && (
          <View className="items-center">
            <Mascot mood="happy" size={120} />
          </View>
        )}
        {data && (
          <LeftoversReview
            result={data.result}
            recipes={data.recipes}
            busy={saving}
            onConfirm={saved || target.readOnly ? undefined : confirm}
            hideTotals={saved || target.readOnly}
            summary={saved || target.readOnly ? <MacroCard intake={data.result.intake} /> : undefined}
          />
        )}
      </Page>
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
