import { Button, Card, Chip, ListGroup, Spinner, Typography } from 'heroui-native';
import { useEffect, useState } from 'react';
import { Image, Modal, View } from 'react-native';

import type { IntakeMeal, Patient } from '../api';
import { Icon } from '../icons';
import { Notice, Page, TopBar } from '../layout';
import { Mascot, MascotDot, MascotEmpty } from '../Mascot';
import { formatDay, formatTime, isToday } from '../nurse/intake';
import { MEALS } from '../nurse/TrayFlow';
import { PhotoGuide } from '../PhotoGuide';
import { shortCode } from '../storage';

// The patient view's screens as plain display components (state lives in PatientApp), so the
// dev gallery (src/dev) can render them with sample data. No amounts or warnings here: the
// patient only sees what to photograph next and whether a meal was confirmed.

type HomeProps = {
  patient: Patient;
  waiting: { meal: string | null } | null; // before photo sent, after photo still to come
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
  const mealName = waiting?.meal ? MEALS[waiting.meal] ?? null : null;
  const [guide, setGuide] = useState(false);
  useEffect(() => {
    if (!openHelp) return;
    setGuide(true);
    onHelpOpened?.();
  }, [openHelp, onHelpOpened]);
  const patientButton = (
    <Button variant="secondary" size="md" onPress={onProfile} accessibilityLabel={`Pacient ${shortCode(patient.code)}, profil`}>
      <MascotDot size={22} />
      <Button.Label>{shortCode(patient.code)}</Button.Label>
    </Button>
  );
  return (
    <View className="flex-1 bg-background">
      <Modal visible={guide} animationType="slide" presentationStyle="fullScreen" onRequestClose={() => setGuide(false)}>
        <PhotoGuide onDone={() => setGuide(false)} doneLabel="Rozumím" />
      </Modal>
      <TopBar right={patientButton} />
      <Page
        refreshing={refreshing}
        onRefresh={onRefresh}
        footer={
          <View className="flex-row gap-2">
            <Button size="lg" className="flex-1" isDisabled={!!busy} onPress={onPhoto}>
              {busy ? <Spinner color="#ffffff" /> : <Icon name="camera" tone="accent-foreground" />}
              <Button.Label>{busy ?? (waiting ? 'Vyfotit po jídle' : 'Vyfotit jídlo')}</Button.Label>
            </Button>
            {needsHelp ? (
              <Button size="lg" variant="secondary" onPress={() => setGuide(true)} className="border-2 border-accent">
                <Icon name="help" size={22} tone="accent" />
                <Button.Label>Jak fotit</Button.Label>
              </Button>
            ) : (
              <Button size="lg" variant="secondary" isIconOnly onPress={() => setGuide(true)} accessibilityLabel="Jak vyfotit tác">
                <Icon name="help" size={22} />
              </Button>
            )}
          </View>
        }
      >
        <View className="flex-row items-center gap-3">
          <View className="flex-1 gap-1">
            <Typography.Heading type="h3">{waiting ? 'Dobrou chuť' : 'Dobrý den'}</Typography.Heading>
            <Typography color="muted">{waiting ? 'Až dojíte, vyfoťte podnos znovu.' : 'Než začnete jíst, vyfoťte podnos.'}</Typography>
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
              title="Foto před jídlem"
              text={waiting ? `Odesláno${mealName ? ` · ${mealName}` : ''}` : 'Celý podnos i se štítkem.'}
              line
            />
            <StepRow n={2} state={waiting ? 'active' : 'locked'} title="Foto po jídle" text="Stejný podnos i se zbytky." />
          </Card.Body>
        </Card>
        <View className="gap-2 pt-2">
          <Typography type="body-sm" weight="semibold" color="muted" accessibilityRole="header" className="px-1">
            Moje jídla
          </Typography>
          {meals.length === 0 ? (
            <MascotEmpty text="Zatím žádná jídla." />
          ) : (
            <ListGroup>
              {meals.map((m) => (
                <PatientMealRow key={`${m.at}-${m.after_document_reference_id ?? ''}`} meal={m} />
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
      <TopBar onBack={onBack} title="Můj profil" />
      <Page
        footer={
          <>
            <Button variant="secondary" onPress={onScanAnother}>
              <Icon name="qr" />
              <Button.Label>Naskenovat jiný náramek</Button.Label>
            </Button>
            <Button variant="ghost" size="sm" onPress={onSwitchRole}>
              Přepnout zobrazení
            </Button>
          </>
        }
      >
        <Card>
          <Card.Body className="items-center gap-2 py-2">
            <Mascot size={96} />
            <Typography type="h4" weight="bold">
              Pacient {shortCode(patient.code)}
            </Typography>
            <Typography color="muted" align="center">
              Náramek je uložený v telefonu na 7 dní.
            </Typography>
          </Card.Body>
        </Card>
      </Page>
    </View>
  );
}

type StepState = 'done' | 'active' | 'locked';

// One step of the meal: green check when sent, red number when it is the next thing to do.
function StepRow({ n, state, title, text, line = false }: { n: number; state: StepState; title: string; text: string; line?: boolean }) {
  const circle = state === 'done' ? 'bg-muted' : state === 'active' ? 'bg-accent' : 'bg-surface-secondary';
  return (
    <View className="flex-row gap-3" accessibilityLabel={`${n}. ${title}. ${state === 'done' ? 'Hotovo. ' : ''}${text}`}>
      <View className="items-center">
        <View className={`size-9 items-center justify-center rounded-full ${circle}`}>
          {state === 'done' ? (
            <Icon name="check" size={18} tone="accent-foreground" />
          ) : (
            <Typography weight="bold" className={state === 'active' ? 'text-accent-foreground' : 'text-muted'}>
              {n}
            </Typography>
          )}
        </View>
        {line && <View className={`my-1 w-0.5 flex-1 rounded-full ${state === 'done' ? 'bg-muted' : 'bg-border'}`} />}
      </View>
      <View className={`flex-1 ${line ? 'pb-5' : ''}`}>
        <Typography weight="semibold" className={state === 'locked' ? 'text-muted' : undefined}>
          {title}
        </Typography>
        <Typography type="body-sm" color="muted">
          {text}
        </Typography>
      </View>
    </View>
  );
}

function PatientMealRow({ meal }: { meal: IntakeMeal }) {
  const confirmed = meal.status === 'final';
  const day = isToday(meal.at) ? 'Dnes' : formatDay(meal.at);
  return (
    <ListGroup.Item disabled>
      <ListGroup.ItemContent>
        <ListGroup.ItemTitle>{meal.meal ? MEALS[meal.meal] ?? meal.meal : 'Jídlo'}</ListGroup.ItemTitle>
        <ListGroup.ItemDescription>
          {day} · {formatTime(meal.at)}
        </ListGroup.ItemDescription>
      </ListGroup.ItemContent>
      <Chip size="md" variant="soft" color={confirmed ? 'default' : 'warning'}>
        {confirmed ? 'Potvrzeno' : 'Čeká na potvrzení'}
      </Chip>
    </ListGroup.Item>
  );
}

type ResultProps = {
  status: 'sending' | 'sent' | 'failed';
  afterUri: string | null;
  message?: string | null; // why it failed
  onRetry: () => void; // send the same photo again
  onRetake: () => void;
  onHome: () => void;
};

// After the after photo: did it arrive? If not, the photo can be sent again; leaving is safe,
// the home page keeps offering the after photo.
export function PatientResultView({ status, afterUri, message, onRetry, onRetake, onHome }: ResultProps) {
  const footer =
    status === 'sent' ? (
      <Button size="lg" onPress={onHome}>
        Hotovo
      </Button>
    ) : status === 'failed' ? (
      <>
        <Button size="lg" onPress={onRetry}>
          Odeslat znovu
        </Button>
        <Button variant="secondary" onPress={onRetake}>
          <Icon name="camera" tone="foreground" />
          <Button.Label>Vyfotit znovu</Button.Label>
        </Button>
        <Button variant="ghost" size="sm" onPress={onHome}>
          Zpět
        </Button>
      </>
    ) : null;
  return (
    <View className="flex-1 bg-background">
      <TopBar />
      <Page scroll={false} footer={footer}>
        <View className="items-center justify-center gap-4 pt-20">
          {status === 'sending' && (
            <>
              <Mascot mood="thinking" size={144} />
              <Spinner size="sm" />
            </>
          )}
          {status === 'sent' && <Mascot mood="happy" size={144} />}
          {status === 'failed' && <Mascot mood="worried" size={144} />}
          <Typography.Heading type="h3" align="center" accessibilityRole="alert">
            {status === 'sending' ? 'Odesílám fotku…' : status === 'sent' ? 'Fotky odeslány ke kontrole' : 'Fotku se nepodařilo odeslat'}
          </Typography.Heading>
          {status === 'failed' && (
            <Typography color="muted" align="center">
              {message ?? 'Zkuste to znovu.'}
            </Typography>
          )}
          {afterUri && <Image source={{ uri: afterUri }} className="size-24 rounded-2xl" accessibilityLabel="Foto po jídle" />}
        </View>
      </Page>
    </View>
  );
}
