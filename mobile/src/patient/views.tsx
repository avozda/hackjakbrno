import { Avatar, Button, Card, Chip, ListGroup, Spinner, Typography } from 'heroui-native';
import { Image, View } from 'react-native';

import type { Patient } from '../api';
import { Icon } from '../icons';
import { Notice, Page, TopBar } from '../layout';
import { shortCode } from '../storage';

// The patient view's screens as plain display components (state lives in PatientApp), so the
// dev gallery (src/dev) can render them with sample data.

type HomeProps = { patient: Patient; busy: string | null; error: string | null; onPhoto: () => void; onChangeWristband: () => void; onSwitchRole: () => void };

export function PatientHomeView({ patient, busy, error, onPhoto, onChangeWristband, onSwitchRole }: HomeProps) {
  return (
    <View className="flex-1 bg-background">
      <TopBar />
      <Page
        footer={
          <>
            <Button size="lg" isDisabled={!!busy} onPress={onPhoto}>
              {busy ? <Spinner color="#ffffff" /> : <Icon name="camera" tone="accent-foreground" />}
              <Button.Label>{busy ?? 'Vyfotit jídlo'}</Button.Label>
            </Button>
            <Button variant="ghost" size="sm" onPress={onSwitchRole}>
              Přepnout zobrazení
            </Button>
          </>
        }
      >
        <Typography.Heading type="h3">Dobrý den</Typography.Heading>
        <Card>
          <Card.Body className="flex-row items-center gap-3">
            <Avatar alt="Pacient">
              <Avatar.Fallback />
            </Avatar>
            <View className="flex-1">
              <Card.Title>Pacient {shortCode(patient.code)}</Card.Title>
              <Card.Description>Uloženo v telefonu</Card.Description>
            </View>
            <Button variant="ghost" size="sm" onPress={onChangeWristband}>
              Změnit
            </Button>
          </Card.Body>
        </Card>
        {error && <Notice status="danger">{error}</Notice>}
        <ListGroup>
          <ListGroup.Item disabled>
            <ListGroup.ItemPrefix>
              <StepNumber n={1} />
            </ListGroup.ItemPrefix>
            <ListGroup.ItemContent>
              <ListGroup.ItemTitle>Před jídlem</ListGroup.ItemTitle>
              <ListGroup.ItemDescription>Vyfoťte celý podnos i se štítkem.</ListGroup.ItemDescription>
            </ListGroup.ItemContent>
          </ListGroup.Item>
          <ListGroup.Item disabled>
            <ListGroup.ItemPrefix>
              <StepNumber n={2} />
            </ListGroup.ItemPrefix>
            <ListGroup.ItemContent>
              <ListGroup.ItemTitle>Po jídle</ListGroup.ItemTitle>
              <ListGroup.ItemDescription>Vyfoťte stejný podnos i se zbytky.</ListGroup.ItemDescription>
            </ListGroup.ItemContent>
          </ListGroup.Item>
        </ListGroup>
      </Page>
    </View>
  );
}

function StepNumber({ n }: { n: number }) {
  return (
    <View className="size-8 items-center justify-center rounded-full bg-accent-soft">
      <Typography weight="bold" className="text-accent">
        {n}
      </Typography>
    </View>
  );
}

type AfterProps = { patient: Patient; beforeUri: string | null; busy: string | null; error: string | null; onPhoto: () => void; onBack: () => void };

export function PatientAfterView({ patient, beforeUri, busy, error, onPhoto, onBack }: AfterProps) {
  return (
    <View className="flex-1 bg-background">
      <TopBar onBack={onBack} title={`Pacient ${shortCode(patient.code)}`} right={<Chip size="sm" variant="soft">2 / 2</Chip>} />
      <Page
        footer={
          <Button size="lg" isDisabled={!!busy} onPress={onPhoto}>
            {busy ? <Spinner color="#ffffff" /> : <Icon name="camera" tone="accent-foreground" />}
            <Button.Label>{busy ?? 'Vyfotit po jídle'}</Button.Label>
          </Button>
        }
      >
        <Typography.Heading type="h3">Foto po jídle</Typography.Heading>
        <Card>
          <Card.Body className="flex-row items-center gap-3">
            {beforeUri ? <Image source={{ uri: beforeUri }} className="size-14 rounded-xl" /> : <Icon name="check" tone="success" />}
            <View className="flex-1">
              <Card.Title>Foto před jídlem odesláno</Card.Title>
              <Card.Description>Po jídle vyfoťte stejný podnos i se zbytky.</Card.Description>
            </View>
          </Card.Body>
        </Card>
        {error && <Notice status="danger">{error}</Notice>}
      </Page>
    </View>
  );
}

export function PatientDoneView({ beforeUri, afterUri, onDone }: { beforeUri: string | null; afterUri: string | null; onDone: () => void }) {
  return (
    <View className="flex-1 bg-background">
      <TopBar />
      <Page scroll={false} footer={<Button size="lg" onPress={onDone}>Hotovo</Button>}>
        <View className="items-center justify-center gap-4 pt-24">
          <View className="size-24 items-center justify-center rounded-full bg-success/15">
            <Icon name="check" size={48} tone="success" />
          </View>
          <Typography.Heading type="h3" align="center" accessibilityRole="alert">
            Fotky odeslány ke kontrole
          </Typography.Heading>
          <View className="flex-row gap-2">
            {beforeUri && <Image source={{ uri: beforeUri }} className="size-16 rounded-xl" accessibilityLabel="Foto před jídlem" />}
            {afterUri && <Image source={{ uri: afterUri }} className="size-16 rounded-xl" accessibilityLabel="Foto po jídle" />}
          </View>
        </View>
      </Page>
    </View>
  );
}
