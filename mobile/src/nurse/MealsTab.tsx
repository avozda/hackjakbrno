import { Chip, ListGroup, Spinner, Typography } from 'heroui-native';
import { View } from 'react-native';

import type { IntakeMeal, Patient } from '../api';
import { Icon } from '../icons';
import { Page } from '../layout';
import { formatDay, formatTime, LOW_PERCENT, mealsNewestFirst, usePatientData } from './intake';
import { MEALS } from './TrayFlow';

type Props = { patient: Patient; onOpenTray: () => void; onReview: (meal: IntakeMeal) => void };

export function MealsTab({ patient, onOpenTray, onReview }: Props) {
  const { intake, openTray, error, loading } = usePatientData(patient.patient_id);

  if (loading) {
    return (
      <View className="flex-1 items-center justify-center">
        <Spinner />
      </View>
    );
  }

  const meals = mealsNewestFirst(intake);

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
            // Estimates (e.g. photos the patient sent) open the review; confirmed meals are read-only.
            const reviewable = m.status !== 'final' && !!m.before_document_reference_id && !!m.after_document_reference_id;
            return (
              <ListGroup.Item key={m.at + i} disabled={!reviewable} onPress={reviewable ? () => onReview(m) : undefined}>
                <ListGroup.ItemContent>
                  <ListGroup.ItemTitle>
                    {m.meal ? `${MEALS[m.meal] ?? m.meal} · ` : ''}
                    {formatDay(m.at)} · {formatTime(m.at)}
                  </ListGroup.ItemTitle>
                  <ListGroup.ItemDescription>
                    Energie {pct == null ? '?' : `${Math.round(pct)} %`} · bílkoviny{' '}
                    {m.protein_percent == null ? '?' : `${Math.round(m.protein_percent)} %`}
                  </ListGroup.ItemDescription>
                </ListGroup.ItemContent>
                <ListGroup.ItemSuffix>
                  <View className="flex-row items-center gap-1">
                    {low && (
                      <Chip size="sm" color="warning" variant="soft">
                        Pod {LOW_PERCENT} %
                      </Chip>
                    )}
                    {reviewable ? (
                      <Chip size="sm" color="accent" variant="soft">
                        Zkontrolovat
                      </Chip>
                    ) : (
                      <Chip size="sm" color={m.status === 'final' ? 'success' : 'default'} variant="soft">
                        {m.status === 'final' ? 'Potvrzeno' : 'Odhad'}
                      </Chip>
                    )}
                  </View>
                </ListGroup.ItemSuffix>
              </ListGroup.Item>
            );
          })}
        </ListGroup>
      )}
    </Page>
  );
}
