import { Chip, ListGroup, Typography } from 'heroui-native';
import type { ReactNode } from 'react';
import { View } from 'react-native';

import type { IntakeMeal } from '../api';
import { Icon } from '../icons';
import { Notice, Page } from '../layout';
import { MascotEmpty, MascotLoading } from '../Mascot';
import { PortionRing } from '../PortionRing';
import { shortDate } from '../text';
import { formatDay, formatTime, isConfirmedStatus, isToday, LOW_PERCENT, mealsNewestFirst, type PatientData } from './intake';
import { MEALS } from './TrayFlow';

type Props = { data: PatientData; onAfterPhoto: () => void; onReview: (meal: IntakeMeal) => void };

const pct = (value: number | null) => (value == null ? '?' : `${Math.round(value)} %`);
// Any meal with both photos can be opened: an estimate for review, a confirmed one as a read-only detail.
const hasPhotos = (m: IntakeMeal) => !!m.before_document_reference_id && !!m.after_document_reference_id;

// Meals grouped by what the nurse has to do next: take the after photo, confirm an estimate, nothing.
export function MealsTab({ data, onAfterPhoto, onReview }: Props) {
  const { intake, openTray, error, loading, refreshing, reload } = data;

  if (loading) return <MascotLoading />;

  const meals = mealsNewestFirst(intake);
  const unconfirmed = meals.filter((m) => !isConfirmedStatus(m.status));
  const confirmed = meals.filter((m) => isConfirmedStatus(m.status));
  const waiting = !!openTray?.before_document_reference_id;
  const openTag = openTray?.tray?.result?.tag;

  return (
    <Page refreshing={refreshing} onRefresh={reload}>
      <Typography.Heading type="h3">Jídla</Typography.Heading>
      {error && <Notice status="danger">{error}</Notice>}

      {!waiting && meals.length === 0 && <MascotEmpty text="Zatím nic. Začněte fotkou podnosu tlačítkem +." />}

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

      {unconfirmed.length > 0 && (
        <Section title="Čeká na potvrzení" count={unconfirmed.length}>
          <ListGroup>
            {unconfirmed.map((m, i) => (
              <MealRow key={m.at + i} meal={m} onPress={hasPhotos(m) ? () => onReview(m) : undefined} />
            ))}
          </ListGroup>
        </Section>
      )}

      {/* Confirmed meals: one section and one card per day, newest day first. */}
      {groupByDay(confirmed).map((day) => (
        <Section key={day.key} title={dayTitle(day.meals[0].at)}>
          <ListGroup>
            {day.meals.map((m, i) => (
              <MealRow key={m.at + i} meal={m} showDay={false} onPress={hasPhotos(m) ? () => onReview(m) : undefined} />
            ))}
          </ListGroup>
        </Section>
      ))}
    </Page>
  );
}

// Meals (newest first) split into runs of the same calendar day.
function groupByDay(meals: IntakeMeal[]): { key: string; meals: IntakeMeal[] }[] {
  const days: { key: string; meals: IntakeMeal[] }[] = [];
  for (const m of meals) {
    const key = new Date(m.at).toDateString();
    const last = days[days.length - 1];
    if (last && last.key === key) last.meals.push(m);
    else days.push({ key, meals: [m] });
  }
  return days;
}

// "Dnes · so 28. 11." / "Včera · pá 27. 11." / "čt 26. 11."
function dayTitle(iso: string): string {
  const day = new Date(iso);
  const yesterday = new Date();
  yesterday.setDate(yesterday.getDate() - 1);
  const prefix = isToday(iso) ? 'Dnes · ' : day.toDateString() === yesterday.toDateString() ? 'Včera · ' : '';
  return prefix + formatDay(iso);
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

// The section says the status; the row says how much was eaten: the plate's rim shows the energy
// at a glance, the pills give the exact share of energy and protein.
function MealRow({ meal, onPress, showDay = true }: { meal: IntakeMeal; onPress?: () => void; showDay?: boolean }) {
  const energy = meal.energy_percent;
  return (
    <ListGroup.Item disabled={!onPress} onPress={onPress}>
      <ListGroup.ItemPrefix>
        <PortionRing fraction={energy == null ? null : energy / 100} low={energy != null && energy <= LOW_PERCENT} size={40} />
      </ListGroup.ItemPrefix>
      <ListGroup.ItemContent className="gap-2">
        <ListGroup.ItemTitle>
          {meal.meal ? `${MEALS[meal.meal] ?? meal.meal} · ` : ''}
          {showDay ? `${formatDay(meal.at)} · ` : ''}
          {formatTime(meal.at)}
        </ListGroup.ItemTitle>
        <View className="flex-row flex-wrap gap-2">
          <EatenPill label="energie" value={meal.energy_percent} />
          <EatenPill label="bílkovin" value={meal.protein_percent} />
        </View>
      </ListGroup.ItemContent>
      {onPress && <ListGroup.ItemSuffix />}
    </ListGroup.Item>
  );
}

// "49 % energie": share of the served amount that was eaten; amber at or under the threshold.
function EatenPill({ label, value }: { label: string; value: number | null }) {
  const low = value != null && value <= LOW_PERCENT;
  return (
    <Chip size="sm" color={low ? 'warning' : 'default'} variant="soft" accessibilityLabel={`Snědeno ${pct(value)} ${label}`}>
      {pct(value)} {label}
    </Chip>
  );
}
