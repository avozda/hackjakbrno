import { Avatar, Button, Chip, Spinner, Typography } from 'heroui-native';
import { useState } from 'react';
import { Pressable, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import type { Patient } from '../api';
import { Icon } from '../icons';
import { TopBar } from '../layout';
import { ScanScreen } from '../ScanScreen';
import { shortCode } from '../storage';
import { MealsTab } from './MealsTab';
import { OverviewTab } from './OverviewTab';
import { PatientInfo } from './PatientInfo';
import { ReviewScreen, type ReviewTarget } from './ReviewScreen';
import { captureForPatient, TrayFlow, type TrayStart } from './TrayFlow';

// Nurse view, one patient at a time (scan their wristband): Přehled · ( + ) · Jídla.
// + starts the tray photo flow; the header chip opens the patient page.
type Screen = 'overview' | 'meals' | 'patient';

export function NurseApp({ onSwitchRole }: { onSwitchRole: () => void }) {
  const [patient, setPatient] = useState<Patient | null>(null);
  const [screen, setScreen] = useState<Screen>('overview');
  // Bumped after a confirmed meal so the tabs reload their data.
  const [version, setVersion] = useState(0);
  // + opens the camera directly; the flow screen appears only once there is a photo.
  const [start, setStart] = useState<TrayStart | null>(null);
  const [capturing, setCapturing] = useState(false);
  const [review, setReview] = useState<ReviewTarget | null>(null);

  async function newPhoto() {
    if (!patient || capturing) return;
    setCapturing(true);
    try {
      const next = await captureForPatient(patient.patient_id);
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
        onClose={(changed) => {
          if (changed) setVersion((v) => v + 1);
          setReview(null);
        }}
      />
    );
  }

  if (start) {
    return (
      <TrayFlow
        patient={patient}
        start={start}
        onClose={(changed) => {
          if (changed) setVersion((v) => v + 1);
          setStart(null);
          setScreen('meals');
        }}
      />
    );
  }

  const chip = (
    <Chip variant="soft" onPress={() => setScreen('patient')} accessibilityLabel={`Pacient ${shortCode(patient.code)}`}>
      <Avatar size="sm" alt="Pacient">
        <Avatar.Fallback />
      </Avatar>
      <Chip.Label>{shortCode(patient.code)}</Chip.Label>
    </Chip>
  );

  return (
    <View className="flex-1 bg-background">
      <TopBar right={chip} />
      <View className="flex-1">
        {screen === 'overview' ? (
          <OverviewTab key={`o${version}`} patient={patient} />
        ) : (
          <MealsTab
            key={`m${version}`}
            patient={patient}
            onOpenTray={newPhoto}
            onReview={(m) =>
              m.before_document_reference_id &&
              m.after_document_reference_id &&
              setReview({ beforeId: m.before_document_reference_id, afterId: m.after_document_reference_id })
            }
          />
        )}
      </View>
      <BottomBar screen={screen} onScreen={setScreen} onNew={newPhoto} capturing={capturing} />
    </View>
  );
}

function BottomBar({ screen, onScreen, onNew, capturing }: { screen: Screen; onScreen: (s: Screen) => void; onNew: () => void; capturing: boolean }) {
  const insets = useSafeAreaInsets();
  return (
    <View className="flex-row items-start border-t border-border bg-surface" style={{ paddingBottom: insets.bottom }}>
      <Tab label="Přehled" icon="home" active={screen === 'overview'} onPress={() => onScreen('overview')} />
      <View className="flex-1 items-center">
        <Button isIconOnly size="lg" className="-mt-5 size-14 rounded-full" onPress={onNew} isDisabled={capturing} accessibilityLabel="Nové foto podnosu">
          {capturing ? <Spinner color="#ffffff" /> : <Icon name="plus" color="#ffffff" size={24} />}
        </Button>
        <Typography type="body-xs" color="muted" weight="semibold" className="pb-2 pt-1">
          Nové foto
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
      <View style={{ opacity: active ? 1 : 0.55 }}>
        <Icon name={icon} />
      </View>
      <Typography type="body-xs" weight="semibold" className={active ? 'text-accent' : 'text-muted'}>
        {label}
      </Typography>
    </Pressable>
  );
}
