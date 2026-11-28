import { Button, Spinner, Typography } from 'heroui-native';
import { useEffect, useState } from 'react';
import { Pressable, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import type { IntakeMeal, Patient, PhotoFile, StoredPhoto } from '../api';
import { useDebugHook } from '../dev/debug/hooks';
import { Icon } from '../icons';
import { TopBar } from '../layout';
import { MascotDot } from '../Mascot';
import { ScanScreen } from '../ScanScreen';
import { loadNurseScanned, saveNurseScanned, shortCode } from '../storage';
import { formatDay, usePatientData, type PatientData } from './intake';
import { MealsTab } from './MealsTab';
import { OverviewTab } from './OverviewTab';
import { PatientInfo } from './PatientInfo';
import { ReviewScreen, type ReviewTarget } from './ReviewScreen';
import { captureForPatient, MEALS, TrayFlow, type TrayStart } from './TrayFlow';

// Nurse view, one patient at a time (scan their wristband): Přehled · ( + ) · Jídla.
// + takes a tray photo; the header button opens the patient page.
export type Screen = 'overview' | 'meals' | 'patient';

type NurseAppProps = {
  onSwitchRole: () => void;
  // Opened for one patient from another view (ward board): onExit goes back there instead of scanning.
  initialPatient?: Patient;
  onExit?: () => void;
  title?: string;
  uploadBefore?: (photo: PhotoFile) => Promise<StoredPhoto>;
};

export function NurseApp({ onSwitchRole, initialPatient, onExit, title, uploadBefore }: NurseAppProps) {
  const [patient, setPatient] = useState<Patient | null>(initialPatient ?? null);
  const [screen, setScreen] = useState<Screen>('overview');
  const [start, setStart] = useState<TrayStart | null>(null);
  const [scannedBefore, setScannedBefore] = useState<boolean | null>(null); // null while loading
  useEffect(() => {
    loadNurseScanned()
      .then(setScannedBefore)
      .catch(() => setScannedBefore(true));
  }, []);
  const [capturing, setCapturing] = useState(false);
  const [review, setReview] = useState<ReviewTarget | null>(null);
  // Loaded once for both tabs; reloaded after every flow and on pull to refresh.
  const data = usePatientData(patient?.patient_id ?? null);
  useDebugHook('openPatient', (p) => {
    setPatient(p);
    setScreen('overview');
  });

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
        intro={
          scannedBefore === false
            ? {
                text: 'Náramek s QR kódem má pacient na ruce. Po naskenování se otevřou jeho jídla.',
                image: require('../../assets/guide/wristband.jpg'),
                imageLabel: 'Ilustrace: náramek s QR kódem na ruce pacienta, telefon ho skenuje',
              }
            : undefined
        }
        onPatient={(p) => {
          if (!scannedBefore) {
            setScannedBefore(true);
            saveNurseScanned().catch(() => undefined);
          }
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
        onScanAnother={onExit ?? (() => setPatient(null))}
        scanAnotherLabel={onExit ? 'Zpět na oddělení' : undefined}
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
        uploadBefore={uploadBefore}
        onClose={() => {
          setStart(null);
          setScreen('meals');
          data.reload();
        }}
      />
    );
  }

  return (
    <NurseTabs
      patient={patient}
      data={data}
      screen={screen}
      title={title}
      onBack={onExit}
      capturing={capturing}
      onScreen={setScreen}
      onNew={() => newPhoto('ask')}
      onAfterPhoto={() => newPhoto('after')}
      onReview={(m) =>
        m.before_document_reference_id &&
        m.after_document_reference_id &&
        setReview({
          beforeId: m.before_document_reference_id,
          afterId: m.after_document_reference_id,
          readOnly: m.status === 'final',
          title: m.meal ? `${MEALS[m.meal] ?? m.meal} · ${formatDay(m.at)}` : undefined,
        })
      }
    />
  );
}

type NurseTabsProps = {
  patient: Patient;
  data: PatientData;
  screen: Screen;
  capturing: boolean;
  onScreen: (s: Screen) => void;
  onNew: () => void;
  onAfterPhoto: () => void;
  onReview: (meal: IntakeMeal) => void;
  title?: string;
  onBack?: () => void;
};

// The tabbed home (top bar, Přehled / Jídla, bottom bar) as a display component; also rendered
// by the dev gallery with sample data.
export function NurseTabs({ patient, data, screen, capturing, onScreen, onNew, onAfterPhoto, onReview, title, onBack }: NurseTabsProps) {
  const patientButton = (
    <Button variant="secondary" size="md" onPress={() => onScreen('patient')} accessibilityLabel={`Pacient ${shortCode(patient.code)}, detail`}>
      <MascotDot size={22} />
      <Button.Label>{shortCode(patient.code)}</Button.Label>
    </Button>
  );
  const waiting = !!data.openTray?.before_document_reference_id;

  return (
    <View className="flex-1 bg-background">
      <TopBar right={patientButton} title={title} onBack={onBack} />
      <View className="flex-1">
        {screen === 'meals' ? <MealsTab data={data} onAfterPhoto={onAfterPhoto} onReview={onReview} /> : <OverviewTab data={data} />}
      </View>
      <BottomBar screen={screen} onScreen={onScreen} onNew={onNew} capturing={capturing} waiting={waiting} />
    </View>
  );
}

type BottomBarProps = { screen: Screen; onScreen: (s: Screen) => void; onNew: () => void; capturing: boolean; waiting: boolean };

function BottomBar({ screen, onScreen, onNew, capturing, waiting }: BottomBarProps) {
  const insets = useSafeAreaInsets();
  // The label says what + will do, so the nurse is not surprised by which photo it takes.
  const label = waiting ? 'Foto po jídle' : 'Foto podnosu';
  return (
    <View className="flex-row items-end border-t border-border bg-surface" style={{ paddingBottom: insets.bottom }} accessibilityRole="tablist">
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
      className="min-h-16 flex-1 items-center justify-end gap-1 pb-2"
    >
      <Icon name={icon} tone={active ? 'accent' : 'muted'} />
      <Typography type="body-xs" weight="semibold" className={active ? 'text-accent' : 'text-muted'}>
        {label}
      </Typography>
    </Pressable>
  );
}
