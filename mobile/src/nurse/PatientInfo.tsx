import { Button, Card, ListGroup, Typography } from 'heroui-native';
import { View } from 'react-native';

import type { Patient } from '../api';
import { t } from '../i18n';
import { LanguagePicker } from '../LanguagePicker';
import { Icon } from '../icons';
import { Page, TopBar } from '../layout';
import { Mascot } from '../Mascot';
import { shortCode } from '../storage';
import { lowRule } from './intake';

type Props = { patient: Patient; onBack: () => void; onScanAnother: () => void; onSwitchRole: () => void };

export function PatientInfo({ patient, onBack, onScanAnother, onSwitchRole }: Props) {
  return (
    <View className="flex-1 bg-background">
      <TopBar onBack={onBack} title={t('common.patient', { code: shortCode(patient.code) })} />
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
            <Typography type="code" className="self-center">{patient.code}</Typography>
          </Card.Body>
        </Card>
        <ListGroup>
          <ListGroup.Item disabled>
            <ListGroup.ItemContent>
              <ListGroup.ItemTitle>{t('nurse.alertWhen')}</ListGroup.ItemTitle>
              <ListGroup.ItemDescription>{lowRule()}</ListGroup.ItemDescription>
            </ListGroup.ItemContent>
          </ListGroup.Item>
        </ListGroup>
        <LanguagePicker />
      </Page>
    </View>
  );
}
