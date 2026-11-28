import { Alert, Button, Card, Spinner, Typography } from 'heroui-native';
import { useCallback, useEffect, useState } from 'react';
import { Image, Modal, Pressable, View } from 'react-native';

import {
  confirmLeftovers,
  getOpenTray,
  uploadAfterPhoto,
  uploadPlatePhoto,
  waitForLeftovers,
  waitForTray,
  type LeftoverResult,
  type Patient,
  type TrayMatch,
} from '../api';
import { Icon } from '../icons';
import { Page, TopBar } from '../layout';
import { capturePlatePhoto, type CapturedPhoto } from '../photo';
import { shortCode } from '../storage';
import { KJ_PER_KCAL } from './intake';
import { LeftoversReview } from './LeftoversReview';

export const MEALS: Record<string, string> = { Sn: 'Snídaně', Př: 'Přesnídávka', Ob: 'Oběd', Sv: 'Svačina', Ve: 'Večeře', V2: '2. večeře' };

// What + captured: a new tray (before photo) or the after photo of the patient's open tray.
export type TrayStart =
  | { kind: 'before'; photo: CapturedPhoto }
  | { kind: 'after'; photo: CapturedPhoto; beforeId: string; tray: TrayMatch };

// + opens the camera straight away (no empty screen): the open tray decides whether the photo is
// the after photo of a served meal or the before photo of a new one.
export async function captureForPatient(patientId: string): Promise<TrayStart | null> {
  const open = await getOpenTray(patientId).catch(() => null);
  const photo = await capturePlatePhoto();
  if (!photo) return null;
  return open?.before_document_reference_id && open.tray?.result
    ? { kind: 'after', photo, beforeId: open.before_document_reference_id, tray: open.tray.result }
    : { kind: 'before', photo };
}

type State =
  | { name: 'working'; label: string }
  | { name: 'tray'; tray: TrayMatch }
  | { name: 'review'; afterId: string; result: LeftoverResult; tray: TrayMatch }
  | { name: 'saved'; result: LeftoverResult; tray: TrayMatch }
  | { name: 'error'; message: string };

export function TrayFlow({ patient, start, onClose }: { patient: Patient; start: TrayStart; onClose: (changed: boolean) => void }) {
  const [current, setCurrent] = useState<TrayStart>(start);
  const [state, setState] = useState<State>({ name: 'working', label: '' });
  const [saving, setSaving] = useState(false);
  const [zoom, setZoom] = useState(false);

  const process = useCallback(
    async (s: TrayStart) => {
      try {
        if (s.kind === 'before') {
          setState({ name: 'working', label: 'Čtu štítek…' });
          const stored = await uploadPlatePhoto(patient.patient_id, s.photo);
          const result = await waitForTray(stored.document_reference_id);
          if (result.status === 'failed' || !result.result) throw new Error('Štítek se nepodařilo přečíst.');
          setState({ name: 'tray', tray: result.result });
        } else {
          setState({ name: 'working', label: 'Odhaduji, co pacient snědl…' });
          const stored = await uploadAfterPhoto(s.beforeId, s.photo);
          const result = await waitForLeftovers(stored.document_reference_id);
          if (result.status === 'failed' || !result.result) throw new Error('Odhad se nepodařil.');
          setState({ name: 'review', afterId: stored.document_reference_id, result: result.result, tray: s.tray });
        }
      } catch (e) {
        console.error('tray flow', e);
        setState({ name: 'error', message: e instanceof Error ? e.message : String(e) });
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
    const next = await captureForPatient(patient.patient_id).catch(() => null);
    if (next) setCurrent(next);
  }

  async function confirm(afterId: string, tray: TrayMatch, fractionsLeft: number[]) {
    setSaving(true);
    try {
      const saved = await confirmLeftovers(afterId, fractionsLeft);
      if (!saved.result) throw new Error('Uložení se nepodařilo.');
      setState({ name: 'saved', result: saved.result, tray });
    } catch (e) {
      setState({ name: 'error', message: e instanceof Error ? e.message : String(e) });
    } finally {
      setSaving(false);
    }
  }

  const isAfter = current.kind === 'after';
  const title = state.name === 'review' || state.name === 'saved' ? 'Kontrola' : isAfter ? 'Foto po jídle' : 'Foto před jídlem';

  let footer: React.ReactNode = null;
  if (state.name === 'tray' || state.name === 'saved') {
    footer = (
      <Button size="lg" onPress={() => onClose(state.name === 'saved')}>
        Hotovo
      </Button>
    );
  } else if (state.name === 'error') {
    footer = (
      <>
        <Button size="lg" onPress={() => process(current)}>
          Zkusit znovu
        </Button>
        <Button variant="secondary" onPress={retake}>
          <Icon name="camera" />
          <Button.Label>Vyfotit znovu</Button.Label>
        </Button>
      </>
    );
  }

  return (
    <View className="flex-1 bg-background">
      <TopBar onBack={() => onClose(state.name === 'saved')} title={`${title} · ${shortCode(patient.code)}`} />
      <Page footer={footer}>
        {state.name !== 'review' && state.name !== 'saved' && (
          <Pressable onPress={() => setZoom(true)} accessibilityRole="imagebutton" accessibilityLabel="Zobrazit celou fotku">
            <Image source={{ uri: current.photo.previewUri }} className="h-64 w-full rounded-2xl bg-surface-secondary" />
          </Pressable>
        )}

        {state.name === 'working' && (
          <View className="flex-row items-center gap-2">
            <Spinner size="sm" />
            <Typography color="muted">{state.label}</Typography>
          </View>
        )}

        {state.name === 'error' && (
          <Alert status="danger">
            <Alert.Indicator />
            <Alert.Content>
              <Alert.Title>{state.message}</Alert.Title>
            </Alert.Content>
          </Alert>
        )}

        {state.name === 'tray' && <TrayCard tray={state.tray} />}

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
  return (
    <Card>
      <Card.Body className="gap-1">
        <Card.Title>
          {MEALS[tag.meal ?? ''] ?? tag.meal ?? '?'} · dieta {tag.diet ?? '?'} · {tag.date ?? '?'}
        </Card.Title>
        {tray.recipes.map((r) => (
          <Typography key={`${r.meal}-${r.name}`} type="body-sm">
            {r.name.replace(/^\*+/, '')} · {Math.round(r.energy_kj / KJ_PER_KCAL)} kcal
          </Typography>
        ))}
        {tray.recipes.length > 0 && (
          <Card.Description>
            Podáno {Math.round((totals.energy_kj ?? 0) / KJ_PER_KCAL)} kcal · bílkoviny {Math.round(totals.protein_g ?? 0)} g
          </Card.Description>
        )}
        {tray.warnings.map((w) => (
          <Typography key={w} type="body-sm" className="text-warning">
            {w}
          </Typography>
        ))}
      </Card.Body>
    </Card>
  );
}
