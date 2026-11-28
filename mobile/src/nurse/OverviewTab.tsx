import { Alert, Card, Spinner, Typography } from 'heroui-native';
import { useState } from 'react';
import { Pressable, View } from 'react-native';

import type { Patient } from '../api';
import { Page } from '../layout';
import { formatDay, formatTime, isToday, KJ_PER_KCAL, LOW_PERCENT, LOW_RULE, mealsNewestFirst, usePatientData } from './intake';

const PLOT = 140; // px for 100 %

export function OverviewTab({ patient }: { patient: Patient }) {
  const { intake, error, loading } = usePatientData(patient.patient_id);
  const [picked, setPicked] = useState<number | null>(null);

  if (loading) {
    return (
      <View className="flex-1 items-center justify-center">
        <Spinner />
      </View>
    );
  }

  const today = intake?.days.find((d) => isToday(d.date));
  const meals = mealsNewestFirst(intake).slice(0, 8).reverse(); // chronological, newest on the right
  const sel = picked != null ? meals[picked] : meals[meals.length - 1];

  return (
    <Page>
      <Typography.Heading type="h3">Dobrý den</Typography.Heading>

      {error && (
        <Alert status="danger">
          <Alert.Indicator />
          <Alert.Content>
            <Alert.Title>{error}</Alert.Title>
          </Alert.Content>
        </Alert>
      )}

      <Card>
        <Card.Body className="gap-1">
          <Card.Description>Dnes snědeno</Card.Description>
          <Typography type="h2" weight="bold" className="text-accent">
            {today ? Math.round(today.energy_kj / KJ_PER_KCAL) : 0} kcal
          </Typography>
          <Typography color="muted">
            Bílkoviny {today ? Math.round(today.protein_g) : 0} g · {today?.meals ?? 0} jídel
          </Typography>
        </Card.Body>
      </Card>

      {intake?.low_intake && (
        <Alert status="warning">
          <Alert.Indicator />
          <Alert.Content>
            <Alert.Title>{LOW_RULE}</Alert.Title>
          </Alert.Content>
        </Alert>
      )}

      <Card>
        <Card.Body className="gap-3">
          <View>
            <Card.Title>Poslední jídla</Card.Title>
            <Card.Description>% energie z podané porce</Card.Description>
          </View>
          {meals.length === 0 ? (
            <Typography color="muted">Zatím žádné vyhodnocené jídlo.</Typography>
          ) : (
            <>
              {sel && (
                <View className="rounded-xl bg-surface-secondary px-3 py-2">
                  <Typography weight="semibold">
                    {formatDay(sel.at)} {formatTime(sel.at)} · {sel.energy_percent == null ? '?' : `${Math.round(sel.energy_percent)} %`}
                  </Typography>
                  <Typography type="body-sm" color="muted">
                    Bílkoviny {sel.protein_percent == null ? '?' : `${Math.round(sel.protein_percent)} %`} ·{' '}
                    {sel.status === 'final' ? 'potvrzeno' : 'odhad'}
                  </Typography>
                </View>
              )}
              <View style={{ height: PLOT + 18 }}>
                <View className="absolute left-0 right-0 border-t border-dashed border-warning" style={{ bottom: (PLOT * LOW_PERCENT) / 100 }} />
                <View className="absolute left-0 right-0 border-t border-border" style={{ bottom: PLOT }} />
                <View className="absolute bottom-0 left-0 right-0 flex-row items-end gap-2" style={{ height: PLOT + 18 }}>
                  {meals.map((m, i) => {
                    const pct = m.energy_percent ?? 0;
                    const low = m.energy_percent != null && pct <= LOW_PERCENT;
                    const selected = (picked ?? meals.length - 1) === i;
                    return (
                      <Pressable
                        key={m.at + i}
                        onPress={() => setPicked(i)}
                        accessibilityRole="button"
                        accessibilityLabel={`${formatDay(m.at)} ${formatTime(m.at)}: ${Math.round(pct)} %${low ? ', pod hranicí' : ''}`}
                        className="flex-1 items-center justify-end gap-1"
                        style={{ height: PLOT + 18 }}
                      >
                        {low && (
                          <Typography type="body-xs" weight="semibold">
                            {Math.round(pct)}
                          </Typography>
                        )}
                        <View
                          className={`w-full max-w-8 rounded-t-md ${low ? 'bg-warning' : 'bg-muted'} ${selected ? 'opacity-100' : 'opacity-70'}`}
                          style={{ height: Math.max(4, (PLOT * Math.min(pct, 110)) / 100) }}
                        />
                      </Pressable>
                    );
                  })}
                </View>
              </View>
              <View className="flex-row gap-4">
                <Legend className="bg-muted" label={`nad ${LOW_PERCENT} %`} />
                <Legend className="bg-warning" label="pod hranicí" />
              </View>
            </>
          )}
        </Card.Body>
      </Card>
    </Page>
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
