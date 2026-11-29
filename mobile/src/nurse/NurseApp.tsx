import { Button, Spinner, Typography, useToast } from 'heroui-native';
import { useEffect, useState } from 'react';
import { Pressable, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { discardAfterPhoto, getTrayStatus, photoImageUrl, type IntakeMeal, type Patient } from '../api';
import { useDebugHook } from '../dev/debug/hooks';
import { t } from '../i18n';
import { Icon } from '../icons';
import { confirm, notify } from '../ChoiceDialog';
import { TopBar } from '../layout';
import { Mascot } from '../Mascot';
import { FadeSwap, ScreenMotion } from '../motion';
import { capturePlatePhoto } from '../photo';
import { ScanScreen } from '../ScanScreen';
import { addRecentPatient, loadNurseScanned, loadRecentPatients, saveNurseScanned, shortCode, type RecentPatient } from '../storage';
import { friendlyError } from '../text';
import { formatDay, mealsNewestFirst, usePatientData, type PatientData } from './intake';
import { MealsTab } from './MealsTab';
import { OverviewTab } from './OverviewTab';
import { PatientInfo } from './PatientInfo';
import { RecentPatients } from './RecentPatients';
import { ReviewScreen, type Retake, type ReviewTarget, type Saved } from './ReviewScreen';
import { captureForPatient, mealName, TrayFlow, type TrayStart } from './TrayFlow';

// Nurse view, one patient at a time (scan their wristband): Přehled · ( + ) · Jídla.
// + takes a tray photo; the header button opens the patient page. Scanned patients stay in a list
// (back arrow), so switching between them needs no second scan.
export type Screen = 'overview' | 'meals' | 'patient';

export function NurseApp({ onSwitchRole }: { onSwitchRole: () => void }) {
  const [patient, setPatient] = useState<Patient | null>(null);
  const [recent, setRecent] = useState<RecentPatient[] | null>(null); // null while loading
  const [scanning, setScanning] = useState(false);
  useEffect(() => {
    loadRecentPatients()
      .then(setRecent)
      .catch(() => setRecent([]));
  }, []);
  const [screen, setScreen] = useState<Screen>('overview');
  const [start, setStart] = useState<TrayStart | null>(null);
  const [flow, setFlow] = useState(0); // bumped per new photo, so a TrayFlow already on screen starts over
  const [scannedBefore, setScannedBefore] = useState<boolean | null>(null); // null while loading
  useEffect(() => {
    loadNurseScanned()
      .then(setScannedBefore)
      .catch(() => setScannedBefore(true));
  }, []);
  const [capturing, setCapturing] = useState(false);
  const [review, setReview] = useState<ReviewTarget | null>(null);
  const [justSaved, setJustSaved] = useState<string | null>(null); // after photo id: its row in Jídla pulses
  useEffect(() => {
    if (!justSaved) return;
    const timer = setTimeout(() => setJustSaved(null), 6000);
    return () => clearTimeout(timer);
  }, [justSaved]);
  // Loaded once for both tabs; reloaded after every flow and on pull to refresh.
  const data = usePatientData(patient?.patient_id ?? null);
  useDebugHook('openPatient', (p) => open(p));
  const { toast } = useToast();

  // After a confirm the screen closes; the toast says it's saved and offers to reopen it.
  function showSaved(s: Saved, owner: Patient) {
    setScreen('meals');
    setJustSaved(s.afterId);
    toast.show({
      variant: 'default',
      label: t('review.savedToast', { meal: s.title ?? t('common.meal') }),
      description: s.percent == null ? undefined : t('review.savedPercent', { percent: Math.round(s.percent) }),
      icon: <Mascot mood="happy" size={40} />,
      actionLabel: t('review.editAgain'),
      onActionPress: ({ hide }) => {
        hide('all');
        // reopen it for the patient it belongs to, even if the nurse has switched since
        open(owner);
        setReview({ beforeId: s.beforeId, afterId: s.afterId, title: s.title });
      },
      duration: 5000,
    });
  }

  function open(p: Patient) {
    setReview(null);
    setStart(null);
    setPatient(p);
    setScanning(false);
    setScreen('overview');
    addRecentPatient(p)
      .then(setRecent)
      .catch(() => undefined);
  }

  // Wrong tray in a review. 'after': photograph it again first, then drop the old estimate.
  // 'discard': the before photo was the wrong meal (it can't be retaken after eating): drop both.
  const retake: Retake = async (which, beforeId, afterId) => {
    try {
      if (which === 'discard') {
        const sure = await confirm(t('review.discardMeal'), t('review.discardMealText'), t('review.discardMeal'), 'danger', 'trash');
        if (!sure) return;
        await discardAfterPhoto(afterId, 'before');
        setReview(null);
        setStart(null);
        setScreen('meals');
        data.reload();
        return;
      }
      const tray = (await getTrayStatus(beforeId)).result;
      if (!tray) throw new Error(t('review.unavailable'));
      const photo = await capturePlatePhoto({ ghostUri: photoImageUrl(beforeId), title: t('common.photoAfter') });
      if (!photo) return;
      await discardAfterPhoto(afterId, 'after');
      setReview(null);
      setStart({ kind: 'after', photo, beforeId, tray });
      setFlow((n) => n + 1);
    } catch (e) {
      notify(friendlyError(e));
    }
  };

  async function newPhoto(intent: 'ask' | 'after' = 'ask') {
    if (!patient || capturing) return;
    setCapturing(true);
    try {
      const next = await captureForPatient(patient.patient_id, intent);
      if (next) {
        setStart(next);
        setFlow((n) => n + 1);
      }
    } catch (e) {
      console.warn('capture failed', e);
    } finally {
      setCapturing(false);
    }
  }

  if (!patient && recent === null) return null;

  if (!patient && recent?.length && !scanning) {
    return (
      <ScreenMotion id="recent" depth={0}>
        <RecentPatients recent={recent} onOpen={open} onScan={() => setScanning(true)} onRecentChange={setRecent} onSwitchRole={onSwitchRole} />
      </ScreenMotion>
    );
  }

  if (!patient) {
    return (
      <ScreenMotion id="scan" depth={1}>
        <ScanScreen
          title={t('scan.nurseTitle')}
          intro={
            scannedBefore === false
              ? {
                  text: t('scan.nurseIntro'),
                  image: require('../../assets/guide/wristband.jpg'),
                  imageLabel: t('common.wristbandImage'),
                }
              : undefined
          }
          onPatient={(p) => {
            if (!scannedBefore) {
              setScannedBefore(true);
              saveNurseScanned().catch(() => undefined);
            }
            open(p);
          }}
          onCancel={recent?.length ? () => setScanning(false) : undefined}
          exit={recent?.length ? undefined : { label: t('common.switchView'), onPress: onSwitchRole }}
        />
      </ScreenMotion>
    );
  }

  if (screen === 'patient') {
    return (
      <ScreenMotion id="info" depth={2}>
        <PatientInfo
          patient={patient}
          onBack={() => setScreen('overview')}
          onScanAnother={() => {
            setPatient(null);
            setScanning(true);
          }}
          onSwitchRole={onSwitchRole}
        />
      </ScreenMotion>
    );
  }

  if (review) {
    return (
      <ScreenMotion id="review" depth={2}>
        <ReviewScreen
          patient={patient}
          target={review}
          onRetake={retake}
          onClose={(saved) => {
            setReview(null);
            data.reload();
            if (saved) showSaved(saved, patient);
          }}
        />
      </ScreenMotion>
    );
  }

  if (start) {
    return (
      <ScreenMotion id={`flow-${flow}`} depth={2}>
        <TrayFlow
          key={flow}
          patient={patient}
          start={start}
          onRetake={retake}
          onLeave={() => {
            setStart(null);
            setPatient(null); // back to the list: the next patient
          }}
          onClose={(saved) => {
            setStart(null);
            setScreen('meals');
            data.reload();
            if (saved) showSaved(saved, patient);
          }}
        />
      </ScreenMotion>
    );
  }

  return (
    <ScreenMotion id="tabs" depth={1}>
      <NurseTabs
        patient={patient}
        data={data}
        screen={screen}
        onBack={() => setPatient(null)}
        capturing={capturing}
        onScreen={setScreen}
        onNew={() => newPhoto('ask')}
        onAfterPhoto={() => newPhoto('after')}
        highlight={justSaved}
      onReview={(m) =>
          m.before_document_reference_id &&
          m.after_document_reference_id &&
          setReview({
            beforeId: m.before_document_reference_id,
            afterId: m.after_document_reference_id,
            readOnly: m.status === 'final',
            title: m.meal ? `${mealName(m.meal) ?? m.meal} · ${formatDay(m.at)}` : undefined,
          })
        }
      />
    </ScreenMotion>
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
  onBack?: () => void;
  highlight?: string | null;
};

// The tabbed home (top bar, Přehled / Jídla, bottom bar) as a display component; also rendered
// by the dev gallery with sample data.
export function NurseTabs({ patient, data, screen, capturing, onScreen, onNew, onAfterPhoto, onReview, onBack, highlight }: NurseTabsProps) {
  const patientButton = (
    <Button variant="secondary" size="md" onPress={() => onScreen('patient')} accessibilityLabel={t('nurse.patientA11y', { code: shortCode(patient.code) })}>
      <Icon name="user" size={18} />
      <Button.Label>{shortCode(patient.code)}</Button.Label>
    </Button>
  );
  const waiting = !!data.openTray?.before_document_reference_id;
  const toConfirm = mealsNewestFirst(data.intake).filter((m) => m.status !== 'final').length;

  return (
    <View className="flex-1 bg-background">
      <TopBar right={patientButton} onBack={onBack} />
      <View className="flex-1">
        <FadeSwap id={screen}>
          {screen === 'meals' ? <MealsTab data={data} onAfterPhoto={onAfterPhoto} onReview={onReview} highlight={highlight} /> : <OverviewTab data={data} />}
        </FadeSwap>
      </View>
      <BottomBar screen={screen} onScreen={onScreen} onNew={onNew} capturing={capturing} waiting={waiting} toConfirm={toConfirm} />
    </View>
  );
}

type BottomBarProps = { screen: Screen; onScreen: (s: Screen) => void; onNew: () => void; capturing: boolean; waiting: boolean; toConfirm: number };

function BottomBar({ screen, onScreen, onNew, capturing, waiting, toConfirm }: BottomBarProps) {
  const insets = useSafeAreaInsets();
  // The label says what + will do, so the nurse is not surprised by which photo it takes.
  const label = waiting ? t('common.photoAfter') : t('nurse.photoTray');
  return (
    <View className="flex-row items-end border-t border-border bg-surface" style={{ paddingBottom: insets.bottom }} accessibilityRole="tablist">
      <Tab label={t('nurse.overview')} icon="home" active={screen === 'overview'} onPress={() => onScreen('overview')} />
      <View className="flex-1 items-center">
        <Button isIconOnly size="lg" className="-mt-5 size-14 rounded-full" onPress={onNew} isDisabled={capturing} accessibilityLabel={label}>
          {capturing ? <Spinner color="#ffffff" /> : <Icon name={waiting ? 'camera' : 'plus'} tone="accent-foreground" size={24} />}
        </Button>
        <Typography type="body-xs" color="muted" weight="semibold" className="pb-2 pt-1">
          {label}
        </Typography>
      </View>
      <Tab label={t('nurse.meals')} icon="list" active={screen === 'meals'} onPress={() => onScreen('meals')} badge={toConfirm} />
    </View>
  );
}

// badge: meals waiting for confirmation (e.g. an estimate that finished after the nurse moved on).
function Tab({ label, icon, active, onPress, badge = 0 }: { label: string; icon: 'home' | 'list'; active: boolean; onPress: () => void; badge?: number }) {
  return (
    <Pressable
      accessibilityRole="tab"
      accessibilityState={{ selected: active }}
      accessibilityLabel={badge ? `${label}, ${t('nurse.toConfirmA11y', { n: badge })}` : label}
      onPress={onPress}
      className="min-h-16 flex-1 items-center justify-end gap-1 pb-2"
    >
      <View>
        <Icon name={icon} tone={active ? 'accent' : 'muted'} />
        {badge > 0 && (
          <View className="absolute -right-3 -top-1.5 min-w-4 items-center rounded-full bg-warning px-1">
            <Typography type="body-xs" weight="bold" className="text-warning-foreground">
              {badge}
            </Typography>
          </View>
        )}
      </View>
      <Typography type="body-xs" weight="semibold" className={active ? 'text-accent' : 'text-muted'}>
        {label}
      </Typography>
    </Pressable>
  );
}
