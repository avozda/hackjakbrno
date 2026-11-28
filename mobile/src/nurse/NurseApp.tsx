import { Avatar, Button, Spinner, Typography } from 'heroui-native';
import { useState } from 'react';
import { Pressable, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import type { Patient } from '../api';
import { Icon } from '../icons';
import { TopBar } from '../layout';
import { ScanScreen } from '../ScanScreen';
import { shortCode } from '../storage';
import { usePatientData } from './intake';
import { MealsTab } from './MealsTab';
import { OverviewTab } from './OverviewTab';
import { PatientInfo } from './PatientInfo';
import { ReviewScreen, type ReviewTarget } from './ReviewScreen';
import { captureForPatient, TrayFlow, type TrayStart } from './TrayFlow';

// Nurse view, one patient at a time (scan their wristband): Přehled · ( + ) · Jídla.
// + takes a tray photo; the header button opens the patient page.
type Screen = 'overview' | 'meals' | 'patient';

export function NurseApp({ onSwitchRole }: { onSwitchRole: () => void }) {
  const [patient, setPatient] = useState<Patient | null>(null);
  const [screen, setScreen] = useState<Screen>('overview');
  const [start, setStart] = useState<TrayStart | null>(null);
  const [capturing, setCapturing] = useState(false);
  const [review, setReview] = useState<ReviewTarget | null>(null);
  // Loaded once for both tabs; reloaded after every flow and on pull to refresh.
  const data = usePatientData(patient?.patient_id ?? null);

  async function newPhoto(intent: 'ask' | 'after' = 'ask') {
    if (!patient || capturing) return;
    setCapturing(true);
    try {
      const next = await captureForPatient(patient.patient_id, intent);
      if (next) setStart(next);
    } catch (e) {
      console.warn('capture failed', e);
    } finally {
      setCapturing(false);
    }
  }

  if (!patient) {
    return (
      <ScanScreen
        title="Naskenujte náramek pacienta"
        onPatient={(p) => {
          setPatient(p);
          setScreen('overview');
        }}
        exit={{ label: 'Přepnout zobrazení', onPress: onSwitchRole }}
      />
    );
  }

  if (screen === 'patient') {
    return (
      <PatientInfo
        patient={patient}
        onBack={() => setScreen('overview')}
        onScanAnother={() => setPatient(null)}
        onSwitchRole={onSwitchRole}
      />
    );
  }

  if (review) {
    return (
      <ReviewScreen
        patient={patient}
        target={review}
        onClose={() => {
          setReview(null);
          data.reload();
        }}
      />
    );
  }

  if (start) {
    return (
      <TrayFlow
        patient={patient}
        start={start}
        onClose={() => {
          setStart(null);
          setScreen('meals');
          data.reload();
        }}
      />
    );
  }

  const patientButton = (
    <Button variant="secondary" size="md" onPress={() => setScreen('patient')} accessibilityLabel={`Pacient ${shortCode(patient.code)}, detail`}>
      <Avatar size="sm" alt="">
        <Avatar.Fallback />
      </Avatar>
      <Button.Label>{shortCode(patient.code)}</Button.Label>
    </Button>
  );
  const waiting = !!data.openTray?.before_document_reference_id;

  return (
    <View className="flex-1 bg-background">
      <TopBar right={patientButton} />
      <View className="flex-1">
        {screen === 'overview' ? (
          <OverviewTab data={data} />
        ) : (
          <MealsTab
            data={data}
            onAfterPhoto={() => newPhoto('after')}
            onReview={(m) =>
              m.before_document_reference_id &&
              m.after_document_reference_id &&
              setReview({ beforeId: m.before_document_reference_id, afterId: m.after_document_reference_id })
            }
          />
        )}
      </View>
      <BottomBar screen={screen} onScreen={setScreen} onNew={() => newPhoto('ask')} capturing={capturing} waiting={waiting} />
    </View>
  );
}

type BottomBarProps = { screen: Screen; onScreen: (s: Screen) => void; onNew: () => void; capturing: boolean; waiting: boolean };

function BottomBar({ screen, onScreen, onNew, capturing, waiting }: BottomBarProps) {
  const insets = useSafeAreaInsets();
  // The label says what + will do, so the nurse is not surprised by which photo it takes.
  const label = waiting ? 'Foto po jídle' : 'Foto podnosu';
  return (
    <View className="flex-row items-start border-t border-border bg-surface" style={{ paddingBottom: insets.bottom }} accessibilityRole="tablist">
      <Tab label="Přehled" icon="home" active={screen === 'overview'} onPress={() => onScreen('overview')} />
      <View className="flex-1 items-center">
        <Button isIconOnly size="lg" className="-mt-5 size-14 rounded-full" onPress={onNew} isDisabled={capturing} accessibilityLabel={label}>
          {capturing ? <Spinner color="#ffffff" /> : <Icon name={waiting ? 'camera' : 'plus'} tone="accent-foreground" size={24} />}
        </Button>
        <Typography type="body-xs" color="muted" weight="semibold" className="pb-2 pt-1">
          {label}
        </Typography>
      </View>
      <Tab label="Jídla" icon="list" active={screen === 'meals'} onPress={() => onScreen('meals')} />
    </View>
  );
}

function Tab({ label, icon, active, onPress }: { label: string; icon: 'home' | 'list'; active: boolean; onPress: () => void }) {
  return (
    <Pressable
      accessibilityRole="tab"
      accessibilityState={{ selected: active }}
      onPress={onPress}
      className="min-h-16 flex-1 items-center justify-center gap-1"
    >
      <Icon name={icon} tone={active ? 'accent' : 'muted'} />
      <Typography type="body-xs" weight="semibold" className={active ? 'text-accent' : 'text-muted'}>
        {label}
      </Typography>
    </Pressable>
  );
}
