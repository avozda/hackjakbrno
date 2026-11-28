import { Chip, ListGroup, Spinner, Typography } from 'heroui-native';
import { View } from 'react-native';

import type { IntakeMeal } from '../api';
import { Icon } from '../icons';
import { Notice, Page } from '../layout';
import { shortDate } from '../text';
import { formatDay, formatTime, LOW_PERCENT, mealsNewestFirst, type PatientData } from './intake';
import { MEALS } from './TrayFlow';

type Props = { data: PatientData; onAfterPhoto: () => void; onReview: (meal: IntakeMeal) => void };

export function MealsTab({ data, onAfterPhoto, onReview }: Props) {
  const { intake, openTray, error, loading, refreshing, reload } = data;

  if (loading) {
    return (
      <View className="flex-1 items-center justify-center">
        <Spinner />
      </View>
    );
  }

  const meals = mealsNewestFirst(intake);
  const openTag = openTray?.tray?.result?.tag;

  return (
    <Page refreshing={refreshing} onRefresh={reload}>
      <Typography.Heading type="h3">Jídla</Typography.Heading>
      {error && <Notice status="danger">{error}</Notice>}

      {openTray?.before_document_reference_id && (
        <ListGroup>
          <ListGroup.Item onPress={onAfterPhoto}>
            <ListGroup.ItemPrefix>
              <Icon name="camera" tone="accent" />
            </ListGroup.ItemPrefix>
            <ListGroup.ItemContent>
              <ListGroup.ItemTitle>Vyfotit po jídle</ListGroup.ItemTitle>
              <ListGroup.ItemDescription>
                {MEALS[openTag?.meal ?? ''] ?? 'Jídlo'} · {shortDate(openTag?.date)} · čeká na foto
              </ListGroup.ItemDescription>
            </ListGroup.ItemContent>
            <ListGroup.ItemSuffix />
          </ListGroup.Item>
        </ListGroup>
      )}

      {meals.length === 0 ? (
        !openTray?.before_document_reference_id && <Typography color="muted">Zatím nic. Začněte fotkou podnosu tlačítkem +.</Typography>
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
                    {reviewable ? 'Odhad · zkontrolujte' : m.status === 'final' ? 'Potvrzeno' : 'Odhad'} · bílkoviny{' '}
                    {m.protein_percent == null ? '?' : `${Math.round(m.protein_percent)} %`}
                  </ListGroup.ItemDescription>
                </ListGroup.ItemContent>
                {/* Energy eaten is the number that matters: amber at or under the threshold. */}
                <ListGroup.ItemSuffix>
                  <View className="flex-row items-center gap-2">
                    <Chip size="md" color={low ? 'warning' : 'default'} variant="soft" accessibilityLabel={`Energie ${pct == null ? 'neznámá' : `${Math.round(pct)} procent`}`}>
                      {pct == null ? '?' : `${Math.round(pct)} %`}
                    </Chip>
                    {reviewable && <Icon name="chevron" tone="muted" size={18} />}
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
