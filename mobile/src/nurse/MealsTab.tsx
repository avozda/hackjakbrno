import { ListGroup, Typography } from 'heroui-native';
import type { ReactNode } from 'react';
import { Image, View } from 'react-native';

import { photoImageUrl, type IntakeMeal } from '../api';
import { t } from '../i18n';
import { Icon } from '../icons';
import { Notice, Page } from '../layout';
import { MascotEmpty, MascotLoading } from '../Mascot';
import { shortDate } from '../text';
import { formatDay, formatTime, isToday, LOW_PERCENT, mealsNewestFirst, type PatientData } from './intake';
import { mealName } from './TrayFlow';

type Props = { data: PatientData; onAfterPhoto: () => void; onReview: (meal: IntakeMeal) => void };

const pct = (value: number | null) => (value == null ? '?' : `${Math.round(value)} %`);
// Any meal with both photos can be opened: an estimate for review, a confirmed one as a read-only detail.
const hasPhotos = (m: IntakeMeal) => !!m.before_document_reference_id && !!m.after_document_reference_id;

// Meals grouped by what the nurse has to do next: take the after photo, confirm an estimate, nothing.
export function MealsTab({ data, onAfterPhoto, onReview }: Props) {
  const { intake, openTray, error, loading, refreshing, reload } = data;

  if (loading) return <MascotLoading />;

  const meals = mealsNewestFirst(intake);
  const unconfirmed = meals.filter((m) => m.status !== 'final');
  const confirmed = meals.filter((m) => m.status === 'final');
  const waiting = !!openTray?.before_document_reference_id;
  const openTag = openTray?.tray?.result?.tag;

  return (
    <Page refreshing={refreshing} onRefresh={reload}>
      <Typography.Heading type="h3">{t('nurse.meals')}</Typography.Heading>
      {error && <Notice status="danger">{error}</Notice>}

      {!waiting && meals.length === 0 && <MascotEmpty text={t('overview.empty')} />}

      {waiting && (
        <Section title={t('meals.awaitingAfter')}>
          <ListGroup>
            <ListGroup.Item onPress={onAfterPhoto}>
              <ListGroup.ItemPrefix>
                <Icon name="camera" tone="accent" />
              </ListGroup.ItemPrefix>
              <ListGroup.ItemContent>
                <ListGroup.ItemTitle>
                  {mealName(openTag?.meal) ?? t('common.meal')} · {shortDate(openTag?.date)}
                </ListGroup.ItemTitle>
                <ListGroup.ItemDescription>{t('meals.takeAfter')}</ListGroup.ItemDescription>
              </ListGroup.ItemContent>
              <ListGroup.ItemSuffix />
            </ListGroup.Item>
          </ListGroup>
        </Section>
      )}

      {unconfirmed.length > 0 && (
        <Section title={t('common.awaitingConfirm')} count={unconfirmed.length}>
          {/* the only meals the nurse has to act on: outlined like a warning */}
          <ListGroup className="border border-warning/40">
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
  const prefix = isToday(iso) ? `${t('common.today')} · ` : day.toDateString() === yesterday.toDateString() ? `${t('common.yesterday')} · ` : '';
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

// The section says the status; the row shows what was left (the after photo) and how much was
// eaten: one bar for energy (amber at or under the low-intake line), protein as text beside it.
function MealRow({ meal, onPress, showDay = true }: { meal: IntakeMeal; onPress?: () => void; showDay?: boolean }) {
  const energy = meal.energy_percent;
  const low = energy != null && energy <= LOW_PERCENT;
  const title = `${meal.meal ? `${mealName(meal.meal) ?? meal.meal} · ` : ''}${showDay ? `${formatDay(meal.at)} · ` : ''}${formatTime(meal.at)}`;
  const eaten = `${t('meals.eatenA11y', { value: pct(energy), label: t('meals.energy') })}, ${t('meals.eatenA11y', { value: pct(meal.protein_percent), label: t('meals.protein') })}`;
  return (
    <ListGroup.Item disabled={!onPress} onPress={onPress} accessibilityLabel={`${title}. ${eaten}`}>
      <ListGroup.ItemPrefix>
        {meal.after_document_reference_id ? (
          <Image source={{ uri: photoImageUrl(meal.after_document_reference_id) }} className="size-14 rounded-xl bg-surface-secondary" />
        ) : (
          <View className="size-14 items-center justify-center rounded-xl bg-surface-secondary">
            <Icon name="camera" tone="muted" />
          </View>
        )}
      </ListGroup.ItemPrefix>
      <ListGroup.ItemContent className="gap-1.5">
        <ListGroup.ItemTitle>{title}</ListGroup.ItemTitle>
        <View className="h-1.5 overflow-hidden rounded-full bg-surface-secondary">
          <View className={`h-1.5 rounded-full ${low ? 'bg-warning' : 'bg-accent'}`} style={{ width: `${Math.min(energy ?? 0, 100)}%` }} />
        </View>
        <Typography type="body-sm" color="muted">
          <Typography type="body-sm" weight="semibold" className={low ? 'text-warning' : undefined}>
            {pct(energy)} {t('meals.energy')}
          </Typography>
          {` · ${pct(meal.protein_percent)} ${t('meals.protein')}`}
        </Typography>
      </ListGroup.ItemContent>
      {onPress && <ListGroup.ItemSuffix />}
    </ListGroup.Item>
  );
}
