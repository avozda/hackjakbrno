import { Chip, ListGroup, Spinner, Typography } from 'heroui-native';
import { View } from 'react-native';

import type { Patient } from '../api';
import { Icon } from '../icons';
import { Page } from '../layout';
import { formatDay, formatTime, LOW_PERCENT, usePatientData } from './intake';

export function MealsTab({ patient, onOpenTray }: { patient: Patient; onOpenTray: () => void }) {
  const { intake, openTray, error, loading } = usePatientData(patient.patient_id);

  if (loading) {
    return (
      <View className="flex-1 items-center justify-center">
        <Spinner />
      </View>
    );
  }

  const meals = [...(intake?.recent_meals ?? [])].reverse();

  return (
    <Page>
      <Typography.Heading type="h3">Jídla</Typography.Heading>
      {error && <Typography color="muted">{error}</Typography>}

      {openTray?.before_document_reference_id && (
        <ListGroup>
          <ListGroup.Item onPress={onOpenTray}>
            <ListGroup.ItemPrefix>
              <Icon name="camera" />
            </ListGroup.ItemPrefix>
            <ListGroup.ItemContent>
              <ListGroup.ItemTitle>Čeká na foto po jídle</ListGroup.ItemTitle>
              <ListGroup.ItemDescription>
                {openTray.tray?.result?.tag.meal ?? 'Jídlo'} · {openTray.tray?.result?.tag.date ?? ''}
              </ListGroup.ItemDescription>
            </ListGroup.ItemContent>
            <ListGroup.ItemSuffix />
          </ListGroup.Item>
        </ListGroup>
      )}

      {meals.length === 0 ? (
        <Typography color="muted">Zatím žádné vyhodnocené jídlo.</Typography>
      ) : (
        <ListGroup>
          {meals.map((m, i) => {
            const pct = m.energy_percent;
            const low = pct != null && pct <= LOW_PERCENT;
            return (
              <ListGroup.Item key={m.at + i} disabled>
                <ListGroup.ItemContent>
                  <ListGroup.ItemTitle>
                    {formatDay(m.at)} · {formatTime(m.at)}
                  </ListGroup.ItemTitle>
                  <ListGroup.ItemDescription>
                    Energie {pct == null ? '?' : `${Math.round(pct)} %`} · bílkoviny{' '}
                    {m.protein_percent == null ? '?' : `${Math.round(m.protein_percent)} %`}
                  </ListGroup.ItemDescription>
                </ListGroup.ItemContent>
                <ListGroup.ItemSuffix>
                  {low ? (
                    <Chip size="sm" color="warning" variant="soft">
                      Pod {LOW_PERCENT} %
                    </Chip>
                  ) : (
                    <Chip size="sm" color={m.status === 'final' ? 'success' : 'default'} variant="soft">
                      {m.status === 'final' ? 'Potvrzeno' : 'Odhad'}
                    </Chip>
                  )}
                </ListGroup.ItemSuffix>
              </ListGroup.Item>
            );
          })}
        </ListGroup>
      )}
    </Page>
  );
}
