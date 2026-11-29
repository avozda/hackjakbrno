import { Button, Card, Chip, ListGroup, Spinner, Typography } from 'heroui-native';
import { useEffect, useRef, useState } from 'react';
import { Image, Modal, Pressable, View } from 'react-native';
import Animated, { useAnimatedStyle, useReducedMotion, useSharedValue, withSequence, withSpring, withTiming } from 'react-native-reanimated';

import { photoImageUrl, type IntakeMeal, type Patient } from '../api';
import { t } from '../i18n';
import { Icon } from '../icons';
import { LanguagePicker } from '../LanguagePicker';
import { Notice, Page, TopBar } from '../layout';
import { Mascot } from '../Mascot';
import { formatDay, formatTime, isToday } from '../nurse/intake';
import { mealName as nameOfMeal } from '../nurse/TrayFlow';
import { EdgeSwipeBack } from '../backGesture';
import { PhotoGuide } from '../PhotoGuide';
import { shortCode } from '../storage';

// The patient view's screens as plain display components (state lives in PatientApp), so the
// dev gallery (src/dev) can render them with sample data. No amounts or warnings here: the
// patient only sees what to photograph next and whether a meal was confirmed.

type HomeProps = {
  patient: Patient;
  waiting: { meal: string | null; beforeId?: string } | null; // before photo sent, after photo still to come
  meals: IntakeMeal[]; // newest first
  busy: string | null;
  error: string | null;
  refreshing?: boolean;
  onRefresh?: () => void;
  onPhoto: () => void; // before photo, or the after photo when a meal is waiting
  onProfile: () => void;
  needsHelp?: boolean; // two unusable photos in a row: the guide button is highlighted
  openHelp?: boolean; // ...and the guide opens by itself (once per failure, see onHelpOpened)
  onHelpOpened?: () => void;
};

export function PatientHomeView({ patient, waiting, meals, busy, error, refreshing, onRefresh, onPhoto, onProfile, needsHelp = false, openHelp = false, onHelpOpened }: HomeProps) {
  const mealName = nameOfMeal(waiting?.meal);
  const [guide, setGuide] = useState(false);
  const [viewing, setViewing] = useState<Viewing | null>(null);
  useEffect(() => {
    if (!openHelp) return;
    setGuide(true);
    onHelpOpened?.();
  }, [openHelp, onHelpOpened]);
  const patientButton = (
    <Button variant="secondary" size="md" onPress={onProfile} accessibilityLabel={t('patient.profileA11y', { code: shortCode(patient.code) })}>
      <Icon name="user" size={18} />
      <Button.Label>{shortCode(patient.code)}</Button.Label>
    </Button>
  );
  return (
    <View className="flex-1 bg-background">
      <Modal visible={guide} animationType="slide" presentationStyle="fullScreen" onRequestClose={() => setGuide(false)}>
        <EdgeSwipeBack root>
          <PhotoGuide onDone={() => setGuide(false)} onBack={() => setGuide(false)} doneLabel={t('guide.understood')} />
        </EdgeSwipeBack>
      </Modal>
      <SentPhotos viewing={viewing} onClose={() => setViewing(null)} />
      <TopBar right={patientButton} />
      <Page
        refreshing={refreshing}
        onRefresh={onRefresh}
        footer={
          <View className="flex-row gap-2">
            <Button size="lg" className="flex-1" isDisabled={!!busy} onPress={onPhoto}>
              {busy ? <Spinner color="#ffffff" /> : <Icon name="camera" tone="accent-foreground" />}
              <Button.Label>{busy ?? (waiting ? t('patient.photoAfter') : t('patient.photoBefore'))}</Button.Label>
            </Button>
            {needsHelp ? (
              <Button size="lg" variant="secondary" onPress={() => setGuide(true)} className="border-2 border-accent">
                <Icon name="help" size={22} tone="accent" />
                <Button.Label>{t('patient.howTo')}</Button.Label>
              </Button>
            ) : (
              <Button size="lg" variant="secondary" isIconOnly onPress={() => setGuide(true)} accessibilityLabel={t('common.howToPhoto')}>
                <Icon name="help" size={22} />
              </Button>
            )}
          </View>
        }
      >
        <View className="flex-row items-center gap-3">
          <View className="flex-1 gap-1">
            <Typography.Heading type="h3">{waiting ? t('patient.enjoy') : t('patient.hello')}</Typography.Heading>
          </View>
          {/* with a spoon while eating, with a phone when a photo is next */}
          <Mascot mood={waiting ? 'default' : 'photo'} size={88} />
        </View>
        {error && <Notice status="danger">{error}</Notice>}
        <Card>
          <Card.Body className="gap-0">
            <StepRow
              n={1}
              state={waiting ? 'done' : 'active'}
              title={t('common.photoBefore')}
              text={waiting ? `${t('patient.step1Sent')}${mealName ? ` · ${mealName}` : ''}` : t('patient.step1Text')}
              line
              thumb={waiting?.beforeId ? photoImageUrl(waiting.beforeId) : undefined}
              onThumb={() => waiting?.beforeId && setViewing({ title: mealName ?? t('common.photoBefore'), beforeId: waiting.beforeId })}
            />
            <StepRow n={2} state={waiting ? 'active' : 'locked'} title={t('common.photoAfter')} text={t('patient.step2Text')} />
          </Card.Body>
        </Card>
        <View className="gap-2 pt-2">
          <Typography type="body-sm" weight="semibold" color="muted" accessibilityRole="header" className="px-1">
            {t('patient.myMeals')}
          </Typography>
          {meals.length === 0 ? (
            // text only: the heading above already has Porcík
            <Typography color="muted" align="center" className="py-4">
              {t('patient.noMeals')}
            </Typography>
          ) : (
            <ListGroup>
              {meals.map((m) => (
                <PatientMealRow
                  key={`${m.at}-${m.after_document_reference_id ?? ''}`}
                  meal={m}
                  onPress={() =>
                    setViewing({
                      title: nameOfMeal(m.meal) ?? m.meal ?? t('common.meal'),
                      beforeId: m.before_document_reference_id ?? undefined,
                      afterId: m.after_document_reference_id ?? undefined,
                    })
                  }
                />
              ))}
            </ListGroup>
          )}
        </View>
      </Page>
    </View>
  );
}

type ProfileProps = { patient: Patient; onBack: () => void; onScanAnother: () => void; onSwitchRole: () => void };

// Who the photos are sent as, and the way to pair a different wristband.
export function PatientProfileView({ patient, onBack, onScanAnother, onSwitchRole }: ProfileProps) {
  return (
    <View className="flex-1 bg-background">
      <TopBar onBack={onBack} title={t('patient.profile')} />
      <Page
        footer={
          <>
            <Button variant="secondary" onPress={onScanAnother}>
              <Icon name="qr" />
              <Button.Label>{t('common.scanAnother')}</Button.Label>
            </Button>
            <Button variant="ghost" size="sm" onPress={onSwitchRole}>
              {t('common.switchView')}
            </Button>
          </>
        }
      >
        <Card>
          <Card.Body className="items-center gap-2 py-2">
            <Mascot size={96} />
            <Typography type="h4" weight="bold">
              {t('common.patient', { code: shortCode(patient.code) })}
            </Typography>
            <Typography color="muted" align="center">
              {t('patient.savedFor')}
            </Typography>
          </Card.Body>
        </Card>
        <LanguagePicker />
      </Page>
    </View>
  );
}

type StepState = 'done' | 'active' | 'locked';

// One step of the meal: green check when sent, red number when it is the next thing to do.
type StepRowProps = { n: number; state: StepState; title: string; text: string; line?: boolean; thumb?: string; onThumb?: () => void };

// A step that changes while the home screen is open gets a short cue: done → the check springs
// in and the connector draws down; now active → the circle pulses once. Not on first show.
function useStepMotion(state: StepState) {
  const reduced = useReducedMotion();
  const prev = useRef(state);
  const circle = useSharedValue(1);
  const line = useSharedValue(1);
  useEffect(() => {
    const was = prev.current;
    prev.current = state;
    if (reduced || was === state) return;
    if (state === 'done') {
      circle.value = 0.6;
      circle.value = withSpring(1, { damping: 14, stiffness: 260 });
      line.value = 0;
      line.value = withTiming(1, { duration: 240 });
    } else if (state === 'active') {
      circle.value = withSequence(withTiming(1.08, { duration: 250 }), withTiming(1, { duration: 250 }));
    }
  }, [state, reduced, circle, line]);
  const circleStyle = useAnimatedStyle(() => ({ transform: [{ scale: circle.value }] }));
  const lineStyle = useAnimatedStyle(() => ({ transform: [{ scaleY: line.value }] }));
  return { circleStyle, lineStyle };
}

function StepRow({ n, state, title, text, line = false, thumb, onThumb }: StepRowProps) {
  const motion = useStepMotion(state);
  const circle = state === 'done' ? 'bg-success' : state === 'active' ? 'bg-accent' : 'bg-surface-secondary';
  return (
    <View className="flex-row gap-3" accessibilityLabel={`${n}. ${title}. ${state === 'done' ? `${t('common.done')}. ` : ''}${text}`}>
      <View className="items-center">
        <Animated.View className={`size-9 items-center justify-center rounded-full ${circle}`} style={motion.circleStyle}>
          {state === 'done' ? (
            <Icon name="check" size={18} tone="accent-foreground" />
          ) : (
            <Typography weight="bold" className={state === 'active' ? 'text-accent-foreground' : 'text-muted'}>
              {n}
            </Typography>
          )}
        </Animated.View>
        {line && (
          <Animated.View
            className={`my-1 w-0.5 flex-1 rounded-full ${state === 'done' ? 'bg-success' : 'bg-border'}`}
            style={[{ transformOrigin: 'top' }, motion.lineStyle]}
          />
        )}
      </View>
      <View className={`flex-1 ${line ? 'pb-5' : ''}`}>
        <Typography weight="semibold" className={state === 'locked' ? 'text-muted' : undefined}>
          {title}
        </Typography>
        <Typography type="body-sm" color="muted">
          {text}
        </Typography>
      </View>
      {thumb && (
        <Pressable onPress={onThumb} accessibilityRole="button" accessibilityLabel={t('patient.showPhoto')} className="self-start">
          <Image source={{ uri: thumb }} className="size-14 rounded-xl bg-surface-secondary" />
        </Pressable>
      )}
    </View>
  );
}

type Viewing = { title: string; beforeId?: string; afterId?: string };

// Full-screen look at the photos the patient sent for one meal, so they can check it was the
// right tray. Read only: nothing here changes the meal.
function SentPhotos({ viewing, onClose }: { viewing: Viewing | null; onClose: () => void }) {
  return (
    <Modal visible={!!viewing} animationType="slide" presentationStyle="fullScreen" onRequestClose={onClose}>
      <EdgeSwipeBack root>
        <View className="flex-1 bg-background">
          <TopBar title={viewing?.title} onBack={onClose} />
          <Page>
            {/* side by side, so both fit on the screen and can be compared */}
            <View className="flex-row gap-2">
              {viewing?.beforeId && <SentPhoto label={t('common.photoBefore')} id={viewing.beforeId} />}
              {viewing?.afterId && <SentPhoto label={t('common.photoAfter')} id={viewing.afterId} />}
            </View>
          </Page>
        </View>
      </EdgeSwipeBack>
    </Modal>
  );
}

function SentPhoto({ label, id }: { label: string; id: string }) {
  return (
    <View className="max-w-[50%] flex-1 gap-2">
      <Typography type="body-sm" weight="semibold" color="muted" className="px-1">
        {label}
      </Typography>
      <Image source={{ uri: photoImageUrl(id) }} className="aspect-[3/4] w-full rounded-2xl bg-surface-secondary" accessibilityLabel={label} />
    </View>
  );
}

function PatientMealRow({ meal, onPress }: { meal: IntakeMeal; onPress: () => void }) {
  const confirmed = meal.status === 'final';
  const day = isToday(meal.at) ? t('common.today') : formatDay(meal.at);
  return (
    <ListGroup.Item onPress={onPress} disabled={!meal.before_document_reference_id && !meal.after_document_reference_id}>
      <ListGroup.ItemContent>
        <ListGroup.ItemTitle>{meal.meal ? nameOfMeal(meal.meal) ?? meal.meal : t('common.meal')}</ListGroup.ItemTitle>
        <ListGroup.ItemDescription>
          {day} · {formatTime(meal.at)}
        </ListGroup.ItemDescription>
      </ListGroup.ItemContent>
      <Chip size="md" variant="soft" color={confirmed ? 'default' : 'warning'}>
        {confirmed ? t('common.confirmed') : t('common.awaitingConfirm')}
      </Chip>
    </ListGroup.Item>
  );
}

type ResultProps = {
  status: 'sending' | 'sent' | 'failed';
  afterUri: string | null;
  beforeUri?: string | null; // shown next to the after photo once sent
  message?: string | null; // why it failed
  onRetry: () => void; // send the same photo again
  onRetake: () => void;
  onHome: () => void;
};

// After the after photo: did it arrive? If not, the photo can be sent again; leaving is safe,
// the home page keeps offering the after photo.
export function PatientResultView({ status, afterUri, beforeUri, message, onRetry, onRetake, onHome }: ResultProps) {
  const footer =
    status === 'sent' ? (
      <Button size="lg" onPress={onHome}>
        {t('common.done')}
      </Button>
    ) : status === 'failed' ? (
      <>
        <Button size="lg" onPress={onRetry}>
          {t('patient.sendAgain')}
        </Button>
        <Button variant="secondary" onPress={onRetake}>
          <Icon name="camera" tone="foreground" />
          <Button.Label>{t('common.retake')}</Button.Label>
        </Button>
        <Button variant="ghost" size="sm" onPress={onHome}>
          {t('common.back')}
        </Button>
      </>
    ) : null;
  return (
    <View className="flex-1 bg-background">
      <TopBar />
      <Page scroll={false} footer={footer}>
        <View className="items-center justify-center gap-4 pt-20">
          {status === 'sending' && <Mascot mood="thinking" size={144} />}
          {status === 'sent' && <Mascot mood="happy" size={144} />}
          {/* no worried face for the patient: a failed upload is not their fault */}
          {status === 'failed' && <Mascot size={144} />}
          <Typography.Heading type="h3" align="center" accessibilityRole="alert">
            {status === 'sending' ? t('patient.sendingPhoto') : status === 'sent' ? t('patient.sent') : t('patient.sendFailed')}
          </Typography.Heading>
          {status === 'failed' && (
            <Typography color="muted" align="center">
              {message ?? t('patient.tryLater')}
            </Typography>
          )}
          {status === 'sent' && (
            <Typography color="muted" align="center">
              {t('patient.nextTime')}
            </Typography>
          )}
          <View className="flex-row justify-center gap-2">
            {status === 'sent' && beforeUri && <Image source={{ uri: beforeUri }} className="size-24 rounded-2xl bg-surface-secondary" accessibilityLabel={t('common.photoBefore')} />}
            {afterUri && <Image source={{ uri: afterUri }} className="size-24 rounded-2xl" accessibilityLabel={t('common.photoAfter')} />}
          </View>
        </View>
      </Page>
    </View>
  );
}
