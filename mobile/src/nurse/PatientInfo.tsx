import { Avatar, Button, Card, ListGroup, Typography } from 'heroui-native';
import { View } from 'react-native';

import type { Patient } from '../api';
import { Icon } from '../icons';
import { Page, TopBar } from '../layout';
import { shortCode } from '../storage';
import { LOW_RULE } from './intake';

type Props = { patient: Patient; onBack: () => void; onScanAnother: () => void; onSwitchRole: () => void };

export function PatientInfo({ patient, onBack, onScanAnother, onSwitchRole }: Props) {
  return (
    <View className="flex-1 bg-background">
      <TopBar onBack={onBack} title={`Pacient ${shortCode(patient.code)}`} />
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
            <Avatar size="lg" alt="Pacient">
              <Avatar.Fallback />
            </Avatar>
            <Typography type="h4" weight="bold">
              Pacient {shortCode(patient.code)}
            </Typography>
            <Typography type="code">{patient.code}</Typography>
          </Card.Body>
        </Card>
        <ListGroup>
          <ListGroup.Item disabled>
            <ListGroup.ItemContent>
              <ListGroup.ItemTitle>Upozornění</ListGroup.ItemTitle>
              <ListGroup.ItemDescription>{LOW_RULE}</ListGroup.ItemDescription>
            </ListGroup.ItemContent>
          </ListGroup.Item>
          <ListGroup.Item disabled>
            <ListGroup.ItemContent>
              <ListGroup.ItemTitle>Záznam</ListGroup.ItemTitle>
              <ListGroup.ItemDescription>Patient/{patient.patient_id}</ListGroup.ItemDescription>
            </ListGroup.ItemContent>
          </ListGroup.Item>
        </ListGroup>
      </Page>
    </View>
  );
}
