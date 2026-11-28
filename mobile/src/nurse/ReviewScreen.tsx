import { Alert, Button, Spinner } from 'heroui-native';
import { useEffect, useState } from 'react';
import { Image, Modal, Pressable, View } from 'react-native';

import { confirmLeftovers, getLeftovers, getTrayStatus, photoImageUrl, type LeftoverResult, type Patient, type Recipe } from '../api';
import { Page, TopBar } from '../layout';
import { shortCode } from '../storage';
import { LeftoversReview } from './LeftoversReview';

export type ReviewTarget = { beforeId: string; afterId: string };

// Opens an existing estimate (e.g. photos the patient sent) so the nurse can confirm or
// correct it in grams.
export function ReviewScreen({ patient, target, onClose }: { patient: Patient; target: ReviewTarget; onClose: (changed: boolean) => void }) {
  const [data, setData] = useState<{ result: LeftoverResult; recipes: Recipe[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [zoom, setZoom] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([getLeftovers(target.afterId), getTrayStatus(target.beforeId)])
      .then(([left, tray]) => {
        if (!left.result || !tray.result) throw new Error('Odhad není k dispozici.');
        setData({ result: left.result, recipes: tray.result.recipes });
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [target.afterId, target.beforeId]);

  async function confirm(fractionsLeft: number[]) {
    if (!data) return;
    setSaving(true);
    try {
      const res = await confirmLeftovers(target.afterId, fractionsLeft);
      if (!res.result) throw new Error('Uložení se nepodařilo.');
      setData({ ...data, result: res.result });
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  }

  const photos = [
    { id: target.beforeId, label: 'Foto před jídlem' },
    { id: target.afterId, label: 'Foto po jídle' },
  ];

  return (
    <View className="flex-1 bg-background">
      <TopBar onBack={() => onClose(saved)} title={`Kontrola · ${shortCode(patient.code)}`} />
      <Page footer={saved ? <Button size="lg" onPress={() => onClose(true)}>Hotovo</Button> : undefined}>
        <View className="flex-row gap-2">
          {photos.map((p) => (
            <Pressable key={p.id} className="flex-1" onPress={() => setZoom(photoImageUrl(p.id))} accessibilityRole="imagebutton" accessibilityLabel={p.label}>
              <Image source={{ uri: photoImageUrl(p.id) }} className="h-32 w-full rounded-xl bg-surface-secondary" />
            </Pressable>
          ))}
        </View>
        {error && (
          <Alert status="danger">
            <Alert.Indicator />
            <Alert.Content>
              <Alert.Title>{error}</Alert.Title>
            </Alert.Content>
          </Alert>
        )}
        {!data && !error && (
          <View className="items-center py-8">
            <Spinner />
          </View>
        )}
        {data && <LeftoversReview result={data.result} recipes={data.recipes} busy={saving} onConfirm={saved ? undefined : confirm} />}
      </Page>
      <Modal visible={!!zoom} animationType="fade" onRequestClose={() => setZoom(null)} transparent>
        <Pressable className="flex-1 items-center justify-center bg-black" onPress={() => setZoom(null)} accessibilityLabel="Zavřít fotku">
          {zoom && <Image source={{ uri: zoom }} resizeMode="contain" className="h-full w-full" />}
        </Pressable>
      </Modal>
    </View>
  );
}
