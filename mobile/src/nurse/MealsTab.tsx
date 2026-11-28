import { Chip, ListGroup, Spinner, Typography } from 'heroui-native';
import type { ReactNode } from 'react';
import { View } from 'react-native';

import type { IntakeMeal } from '../api';
import { Icon } from '../icons';
import { Notice, Page } from '../layout';
import { shortDate } from '../text';
import { formatDay, formatTime, LOW_PERCENT, mealsNewestFirst, type PatientData } from './intake';
import { MEALS } from './TrayFlow';

type Props = { data: PatientData; onAfterPhoto: () => void; onReview: (meal: IntakeMeal) => void };

const pct = (value: number | null) => (value == null ? '?' : `${Math.round(value)} %`);
// Estimates (e.g. photos the patient sent) can be opened for review; confirmed meals are read-only.
const isReviewable = (m: IntakeMeal) => m.status !== 'final' && !!m.before_document_reference_id && !!m.after_document_reference_id;

// Meals grouped by what the nurse has to do next: take the after photo, check an estimate, nothing.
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
  const toReview = meals.filter(isReviewable);
  const done = meals.filter((m) => !isReviewable(m));
  const waiting = !!openTray?.before_document_reference_id;
  const openTag = openTray?.tray?.result?.tag;

  return (
    <Page refreshing={refreshing} onRefresh={reload}>
      <Typography.Heading type="h3">Jídla</Typography.Heading>
      {error && <Notice status="danger">{error}</Notice>}

      {!waiting && meals.length === 0 && <Typography color="muted">Zatím nic. Začněte fotkou podnosu tlačítkem +.</Typography>}

      {waiting && (
        <Section title="Čeká na foto po jídle">
          <ListGroup>
            <ListGroup.Item onPress={onAfterPhoto}>
              <ListGroup.ItemPrefix>
                <Icon name="camera" tone="accent" />
              </ListGroup.ItemPrefix>
              <ListGroup.ItemContent>
                <ListGroup.ItemTitle>
                  {MEALS[openTag?.meal ?? ''] ?? 'Jídlo'} · {shortDate(openTag?.date)}
                </ListGroup.ItemTitle>
                <ListGroup.ItemDescription>Vyfoťte podnos po jídle</ListGroup.ItemDescription>
              </ListGroup.ItemContent>
              <ListGroup.ItemSuffix />
            </ListGroup.Item>
          </ListGroup>
        </Section>
      )}

      {toReview.length > 0 && (
        <Section title="Ke kontrole" count={toReview.length}>
          <ListGroup>
            {toReview.map((m, i) => (
              <MealRow key={m.at + i} meal={m} status="Odhad, zkontrolujte" onPress={() => onReview(m)} />
            ))}
          </ListGroup>
        </Section>
      )}

      {done.length > 0 && (
        <Section title="Hotovo" count={done.length}>
          <ListGroup>
            {done.map((m, i) => (
              <MealRow key={m.at + i} meal={m} status={m.status === 'final' ? 'Potvrzeno' : 'Odhad'} />
            ))}
          </ListGroup>
        </Section>
      )}
    </Page>
  );
}

function Section({ title, count, children }: { title: string; count?: number; children: ReactNode }) {
  return (
    <View className="gap-2 pt-1">
      <Typography type="body-sm" weight="semibold" color="muted" accessibilityRole="header" className="px-1">
        {title}
        {count != null ? ` · ${count}` : ''}
      </Typography>
      {children}
    </View>
  );
}

function MealRow({ meal, status, onPress }: { meal: IntakeMeal; status: string; onPress?: () => void }) {
  const low = meal.energy_percent != null && meal.energy_percent <= LOW_PERCENT;
  return (
    <ListGroup.Item disabled={!onPress} onPress={onPress}>
      <ListGroup.ItemContent>
        <ListGroup.ItemTitle>
          {meal.meal ? `${MEALS[meal.meal] ?? meal.meal} · ` : ''}
          {formatDay(meal.at)} · {formatTime(meal.at)}
        </ListGroup.ItemTitle>
        <ListGroup.ItemDescription>
          {status} · bílkoviny {pct(meal.protein_percent)}
        </ListGroup.ItemDescription>
      </ListGroup.ItemContent>
      {/* How much of the served energy was eaten, labelled so the number explains itself. */}
      <ListGroup.ItemSuffix>
        <View className="flex-row items-center gap-2">
          <View className="items-center gap-0.5" accessible accessibilityLabel={`Snědeno ${pct(meal.energy_percent)} energie z porce`}>
            <Chip size="md" color={low ? 'warning' : 'default'} variant="soft">
              {pct(meal.energy_percent)}
            </Chip>
            <Typography type="body-xs" color="muted">
              snědeno
            </Typography>
          </View>
          {onPress && <Icon name="chevron" tone="muted" size={18} />}
        </View>
      </ListGroup.ItemSuffix>
    </ListGroup.Item>
  );
}
