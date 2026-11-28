import { Card, Chip, Typography } from 'heroui-native';
import { View } from 'react-native';

import type { IntakeMeal } from '../api';
import { Notice, Page } from '../layout';
import { Mascot, MascotEmpty, MascotLoading } from '../Mascot';
import { formatTime, isToday, KJ_PER_KCAL, LOW_PERCENT, LOW_RULE, mealsNewestFirst, type PatientData } from './intake';

const PLOT = 150; // px for 100 %
const TOP = 18; // room above 100 % for the value label
const AXIS = 40; // width of the % axis labels
const weekday = new Intl.DateTimeFormat('cs-CZ', { weekday: 'short' });

export function OverviewTab({ data }: { data: PatientData }) {
  const { intake, error, loading, refreshing, reload } = data;

  if (loading) return <MascotLoading />;

  const today = intake?.days.find((d) => isToday(d.date));
  const meals = mealsNewestFirst(intake).slice(0, 8).reverse(); // chronological, newest on the right
  const target = intake?.daily_target ?? null;
  const todayKcal = today ? Math.round(today.energy_kj / KJ_PER_KCAL) : 0;
  const todayProtein = today ? Math.round(today.protein_g) : 0;
  const todayCarbs = today?.carbs_g != null ? Math.round(today.carbs_g) : null;
  const targetKcal = target ? Math.round(target.energy_kcal) : null;
  const targetPct = targetKcal && targetKcal > 0 ? Math.min(100, Math.round((100 * todayKcal) / targetKcal)) : null;

  // Cumulative protein debt across tracked days when the patient's daily target is known.
  const trackedDays = intake?.days.length ?? 0;
  const proteinDebt =
    target && trackedDays > 0
      ? Math.round(trackedDays * target.protein_g - (intake?.days.reduce((sum, d) => sum + d.protein_g, 0) ?? 0))
      : null;

  return (
    <Page refreshing={refreshing} onRefresh={reload}>
      <View className="flex-row items-center justify-between gap-2">
        <Typography.Heading type="h3">Přehled</Typography.Heading>
        {intake?.diet != null && (
          <Chip size="sm" variant="soft">
            Dieta {intake.diet}
          </Chip>
        )}
      </View>

      {error && <Notice status="danger">{error}</Notice>}
      {intake?.low_intake && <Notice status="warning">{LOW_RULE}</Notice>}

      <Card>
        <Card.Body className="gap-3">
          <View className="flex-row items-center gap-3">
            <View className="flex-1 gap-1">
              <Card.Description>Dnes snědeno</Card.Description>
              <Typography type="h2" weight="bold" className="text-accent">
                {todayKcal} kcal
              </Typography>
              <Typography color="muted">
                Bílkoviny {todayProtein} g
                {todayCarbs != null ? ` · sacharidy ${todayCarbs} g` : ''} · jídel: {today?.meals ?? 0}
              </Typography>
            </View>
            {/* Low intake is said by the warning above, not by a sad mascot. */}
            <Mascot mood={today?.meals && !intake?.low_intake ? 'happy' : 'default'} size={84} />
          </View>
          {target && targetKcal != null && (
            <View className="gap-1.5 border-t border-border pt-2.5">
              <View className="flex-row items-baseline justify-between gap-2">
                <Typography type="body-xs" color="muted">
                  Denní plán diety {target.diet}: {targetKcal} kcal · {Math.round(target.protein_g)} g B · {Math.round(target.carbs_g)} g S
                </Typography>
                {targetPct != null && (
                  <Typography type="body-xs" weight="semibold">
                    {targetPct} %
                  </Typography>
                )}
              </View>
              <View className="h-1.5 overflow-hidden rounded-full bg-surface-secondary">
                <View className="h-1.5 bg-accent" style={{ width: `${targetPct ?? 0}%` }} />
              </View>
              {proteinDebt != null && proteinDebt > 0 && (
                <Typography type="body-xs" color="muted">
                  Bílkovinný dluh za {trackedDays} {trackedDays === 1 ? 'den' : trackedDays < 5 ? 'dny' : 'dní'}: −{proteinDebt} g
                </Typography>
              )}
            </View>
          )}
        </Card.Body>
      </Card>

      <Card>
        <Card.Body className="gap-3">
          <View>
            <Card.Title>Kolik z porce pacient snědl</Card.Title>
            <Card.Description>Energie v % podané porce · posledních {meals.length || 8} jídel</Card.Description>
          </View>
          {meals.length === 0 ? (
            <MascotEmpty text="Zatím nic. Začněte fotkou podnosu tlačítkem +." />
          ) : (
            <>
              <MealChart meals={meals} />
              <View className="flex-row gap-4" style={{ paddingLeft: AXIS }}>
                <Legend className="bg-accent" label={`nad ${LOW_PERCENT} %`} />
                <Legend className="bg-muted" label={`${LOW_PERCENT} % a méně`} />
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
  const summary = meals
    .map((m) => `${m.meal ?? formatTime(m.at)} ${weekday.format(new Date(m.at))}: ${m.energy_percent == null ? 'neznámo' : `${Math.round(m.energy_percent)} %`}`)
    .join(', ');
  return (
    <View accessible accessibilityRole="image" accessibilityLabel={`Graf snědené energie v procentech porce. ${summary}`}>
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
                  <View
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
              {weekday.format(new Date(m.at))}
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
