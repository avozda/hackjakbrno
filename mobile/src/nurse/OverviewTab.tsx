import { Card, Typography } from 'heroui-native';
import { View } from 'react-native';

import type { IntakeMeal } from '../api';
import { t } from '../i18n';
import { Notice, Page } from '../layout';
import { Mascot, MascotLoading } from '../Mascot';
import { Grow, useGrowOnce } from '../motion';
import { formatTime, formatWeekday, isToday, KJ_PER_KCAL, LOW_PERCENT, lowRule, mealsNewestFirst, type PatientData } from './intake';

const PLOT = 150; // px for 100 %
const TOP = 18; // room above 100 % for the value label
const AXIS = 40; // width of the % axis labels

export function OverviewTab({ data }: { data: PatientData }) {
  const { intake, error, loading, refreshing, reload } = data;

  if (loading) return <MascotLoading />;

  const today = intake?.days.find((d) => isToday(d.date));
  const meals = mealsNewestFirst(intake).slice(0, 8).reverse(); // chronological, newest on the right

  return (
    <Page refreshing={refreshing} onRefresh={reload}>
      <Typography.Heading type="h3">{t('nurse.overview')}</Typography.Heading>

      {error && <Notice status="danger">{error}</Notice>}
      {intake?.low_intake && <Notice status="warning">{lowRule()}</Notice>}

      <Card>
        <Card.Body className="flex-row items-center gap-3">
          <View className="flex-1 gap-1">
            <Card.Description>{t('overview.todayEaten')}</Card.Description>
            <Typography type="h2" weight="bold" className="text-accent">
              {today ? Math.round(today.energy_kj / KJ_PER_KCAL) : 0} kcal
            </Typography>
            <Typography color="muted">
              {t('overview.todayLine', { protein: today ? Math.round(today.protein_g) : 0, meals: today?.meals ?? 0 })}
            </Typography>
          </View>
          <Mascot mood={intake?.low_intake ? 'worried' : today?.meals ? 'happy' : 'default'} size={84} />
        </Card.Body>
      </Card>

      <Card>
        <Card.Body className="gap-3">
          <View>
            <Card.Title>{t('overview.chartTitle')}</Card.Title>
            <Card.Description>{t('overview.chartDesc', { n: meals.length || 8 })}</Card.Description>
          </View>
          {meals.length === 0 ? (
            // no second mascot here: the card above already has one
            <Typography color="muted" align="center" className="py-4">
              {t('overview.empty')}
            </Typography>
          ) : (
            <>
              <MealChart meals={meals} />
              <View className="flex-row gap-4" style={{ paddingLeft: AXIS }}>
                <Legend className="bg-accent" label={t('overview.above', { percent: LOW_PERCENT })} />
                <Legend className="bg-muted" label={t('overview.atOrBelow', { percent: LOW_PERCENT })} />
              </View>
            </>
          )}
        </Card.Body>
      </Card>
    </Page>
  );
}

// Bars = share of the served energy eaten per meal. Y axis in % (0 / 50 / 100, the dashed line is
// the low-intake threshold), X axis = the meal and its day, oldest on the left.
function MealChart({ meals }: { meals: IntakeMeal[] }) {
  const grow = useGrowOnce(`chart:${meals.map((m) => m.at).join(',')}`);
  const summary = meals
    .map((m) => `${m.meal ?? formatTime(m.at)} ${formatWeekday(m.at)}: ${m.energy_percent == null ? t('overview.unknown') : `${Math.round(m.energy_percent)} %`}`)
    .join(', ');
  return (
    <View accessible accessibilityRole="image" accessibilityLabel={t('overview.chartA11y', { summary })}>
      <View className="flex-row" style={{ height: PLOT + TOP }}>
        <View style={{ width: AXIS }}>
          {[100, LOW_PERCENT, 0].map((tick) => (
            <Typography key={tick} type="body-xs" color="muted" className="absolute right-2" style={{ bottom: (PLOT * tick) / 100 - 7 }}>
              {tick} %
            </Typography>
          ))}
        </View>
        <View className="flex-1">
          <View className="absolute left-0 right-0 border-t border-border" style={{ bottom: PLOT }} />
          <View className="absolute left-0 right-0 border-t border-dashed border-muted" style={{ bottom: (PLOT * LOW_PERCENT) / 100 }} />
          <View className="absolute bottom-0 left-0 right-0 border-t border-separator" />
          <View className="absolute bottom-0 left-0 right-0 flex-row items-end gap-1.5" style={{ height: PLOT + TOP }}>
            {meals.map((m, i) => {
              const pct = m.energy_percent;
              const low = pct != null && pct <= LOW_PERCENT;
              return (
                <View key={m.at + i} className="flex-1 items-center justify-end gap-0.5">
                  <Typography type="body-xs" weight="semibold">
                    {pct == null ? '?' : Math.round(pct)}
                  </Typography>
                  <Grow
                    play={grow}
                    delay={i * 30}
                    axis="y"
                    className={`w-full max-w-8 rounded-t-md ${low ? 'bg-muted' : 'bg-accent'}`}
                    style={{ height: Math.max(2, (PLOT * Math.min(pct ?? 0, 100)) / 100) }}
                  />
                </View>
              );
            })}
          </View>
        </View>
      </View>
      <View className="flex-row gap-1.5 pt-1.5" style={{ paddingLeft: AXIS }}>
        {meals.map((m, i) => (
          <View key={m.at + i} className="flex-1 items-center">
            <Typography type="body-xs" weight="semibold">
              {m.meal ?? formatTime(m.at)}
            </Typography>
            <Typography type="body-xs" color="muted">
              {formatWeekday(m.at)}
            </Typography>
          </View>
        ))}
      </View>
    </View>
  );
}

function Legend({ className, label }: { className: string; label: string }) {
  return (
    <View className="flex-row items-center gap-1.5">
      <View className={`size-2.5 rounded-sm ${className}`} />
      <Typography type="body-xs" color="muted">
        {label}
      </Typography>
    </View>
  );
}
