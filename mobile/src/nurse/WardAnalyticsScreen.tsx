import { Card, Chip, ListGroup, Typography } from 'heroui-native';
import { useCallback, useEffect, useState } from 'react';
import { Pressable, View } from 'react-native';

import {
  getAlertHistory,
  getKitchenWaste,
  getWardAnalytics,
  type AlertEvent,
  type KitchenWasteDish,
  type Patient,
  type WardOverview,
} from '../api';
import { Notice, Page, TopBar } from '../layout';
import { MascotEmpty, MascotLoading } from '../Mascot';
import { shortCode } from '../storage';
import { dishName, friendlyError } from '../text';
import { formatDay, formatTime, LOW_PERCENT } from './intake';

type Section = 'ward' | 'kitchen';

type ViewProps = {
  ward: WardOverview | null;
  dishes: KitchenWasteDish[];
  alerts: AlertEvent[];
  loading: boolean;
  refreshing: boolean;
  error: string | null;
  onRefresh: () => void;
  onBack: () => void;
  onSelectPatient?: (patient: Patient) => void;
  initialSection?: Section;
};

// Ward-wide malnutrition overview (IRIS FHIR SQL Builder + Interoperability AlertLog)
// and per-dish kitchen waste ranking (IntakeSQL.* JOIN Kitchen.*).
export function WardAnalyticsScreen({
  onBack,
  onSelectPatient,
}: {
  onBack: () => void;
  onSelectPatient?: (patient: Patient) => void;
}) {
  const [ward, setWard] = useState<WardOverview | null>(null);
  const [dishes, setDishes] = useState<KitchenWasteDish[]>([]);
  const [alerts, setAlerts] = useState<AlertEvent[]>([]);
  const [pending, setPending] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let alive = true;
    setPending(true);
    Promise.allSettled([getWardAnalytics(), getKitchenWaste(30), getAlertHistory(20)])
      .then(([w, k, a]) => {
        if (!alive) return;
        const errs: string[] = [];
        if (w.status === 'fulfilled') setWard(w.value);
        else errs.push(friendlyError(w.reason));
        if (k.status === 'fulfilled') setDishes(k.value.dishes);
        else errs.push(friendlyError(k.reason));
        if (a.status === 'fulfilled') setAlerts(a.value.alerts);
        setError(errs.length === 2 ? errs[0] : null);
      })
      .finally(() => alive && setPending(false));
    return () => {
      alive = false;
    };
  }, [tick]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  const hasData = ward !== null || dishes.length > 0 || alerts.length > 0;

  return (
    <WardAnalyticsView
      ward={ward}
      dishes={dishes}
      alerts={alerts}
      loading={pending && !hasData}
      refreshing={pending && hasData}
      error={error}
      onRefresh={reload}
      onBack={onBack}
      onSelectPatient={onSelectPatient}
    />
  );
}

export function WardAnalyticsView({
  ward,
  dishes,
  alerts,
  loading,
  refreshing,
  error,
  onRefresh,
  onBack,
  onSelectPatient,
  initialSection = 'ward',
}: ViewProps) {
  const [section, setSection] = useState<Section>(initialSection);

  return (
    <View className="flex-1 bg-background">
      <TopBar onBack={onBack} title="Přehled oddělení" />
      {loading ? (
        <MascotLoading />
      ) : (
        <Page refreshing={refreshing} onRefresh={onRefresh}>
          <View className="flex-row gap-2">
            <Pressable className="flex-1" onPress={() => setSection('ward')} accessibilityRole="tab" accessibilityState={{ selected: section === 'ward' }}>
              <Chip
                size="lg"
                variant={section === 'ward' ? 'primary' : 'soft'}
                color={section === 'ward' ? 'accent' : 'default'}
                className="justify-center"
              >
                Oddělení{ward ? ` (${ward.patients_tracked})` : ''}
              </Chip>
            </Pressable>
            <Pressable className="flex-1" onPress={() => setSection('kitchen')} accessibilityRole="tab" accessibilityState={{ selected: section === 'kitchen' }}>
              <Chip
                size="lg"
                variant={section === 'kitchen' ? 'primary' : 'soft'}
                color={section === 'kitchen' ? 'accent' : 'default'}
                className="justify-center"
              >
                Kuchyně{dishes.length > 0 ? ` (${dishes.length})` : ''}
              </Chip>
            </Pressable>
          </View>

          {error && <Notice status="danger">{error}</Notice>}

          {section === 'ward' ? (
            <WardSection ward={ward} alerts={alerts} onSelectPatient={onSelectPatient} />
          ) : (
            <KitchenSection dishes={dishes} />
          )}
        </Page>
      )}
    </View>
  );
}

function WardSection({
  ward,
  alerts,
  onSelectPatient,
}: {
  ward: WardOverview | null;
  alerts: AlertEvent[];
  onSelectPatient?: (patient: Patient) => void;
}) {
  const patients = ward?.patients ?? [];
  const flagged = ward?.patients_flagged ?? 0;
  const unconfirmed = ward?.unconfirmed_total ?? patients.reduce((s, p) => s + (p.unconfirmed_meals ?? 0), 0);

  return (
    <View className="gap-3">
      <View className="flex-row gap-3">
        <Card className="flex-1">
          <Card.Body className="gap-1">
            <Card.Description>Sledovaných</Card.Description>
            <Typography type="h2" weight="bold">
              {ward?.patients_tracked ?? 0}
            </Typography>
            <Typography type="body-xs" color="muted">
              {unconfirmed > 0 ? `ke kontrole: ${unconfirmed}` : 'vše potvrzeno'}
            </Typography>
          </Card.Body>
        </Card>
        <Card className={flagged > 0 ? 'flex-1 border border-warning' : 'flex-1'}>
          <Card.Body className="gap-1">
            <Card.Description>Nízký příjem</Card.Description>
            <Typography type="h2" weight="bold" className={flagged > 0 ? 'text-warning' : 'text-accent'}>
              {flagged}
            </Typography>
            <Typography type="body-xs" color="muted">
              aktivní FHIR Flag
            </Typography>
          </Card.Body>
        </Card>
      </View>

      <View className="gap-2">
        <Typography type="body-sm" weight="semibold" color="muted" className="px-1">
          Pacienti na oddělení
        </Typography>
        {patients.length === 0 ? (
          <MascotEmpty text="Zatím žádná vyhodnocená jídla na oddělení." />
        ) : (
          <ListGroup>
            {patients.map((p, idx) => {
              const pid = p.patient_id;
              const low = p.low_intake_flag || (p.avg_energy_percent != null && p.avg_energy_percent <= LOW_PERCENT);
              return (
                <ListGroup.Item
                  key={pid ?? String(idx)}
                  disabled={!pid || !onSelectPatient}
                  onPress={pid && onSelectPatient ? () => onSelectPatient({ patient_id: pid, code: p.code ?? `#${pid}` }) : undefined}
                >
                  <ListGroup.ItemContent className="gap-1.5">
                    <View className="flex-row items-center gap-2">
                      <ListGroup.ItemTitle>Pacient {p.code ? shortCode(p.code) : `#${pid ?? '?'}`}</ListGroup.ItemTitle>
                      {p.low_intake_flag && (
                        <Chip size="sm" color="warning" variant="soft">
                          Upozornění
                        </Chip>
                      )}
                      {(p.unconfirmed_meals ?? 0) > 0 && (
                        <Chip size="sm" color="accent" variant="soft">
                          Ke kontrole: {p.unconfirmed_meals}
                        </Chip>
                      )}
                    </View>
                    <View className="flex-row flex-wrap items-center gap-2">
                      <Chip size="sm" color={low ? 'warning' : 'default'} variant="soft">
                        Průměr {p.avg_energy_percent == null ? '?' : `${Math.round(p.avg_energy_percent)} %`}
                      </Chip>
                      <Typography type="body-xs" color="muted">
                        Jídel: {p.meals}
                        {p.low_meals > 0 ? ` · nízkých: ${p.low_meals}` : ''}
                        {p.last_meal_at ? ` · ${formatDay(p.last_meal_at)}` : ''}
                      </Typography>
                    </View>
                  </ListGroup.ItemContent>
                  {pid && onSelectPatient && <ListGroup.ItemSuffix />}
                </ListGroup.Item>
              );
            })}
          </ListGroup>
        )}
      </View>

      {alerts.length > 0 && (
        <View className="gap-2 pt-1">
          <Typography type="body-sm" weight="semibold" color="muted" className="px-1">
            Poslední upozornění (IRIS Interoperability)
          </Typography>
          <ListGroup>
            {alerts.slice(0, 8).map((a) => (
              <ListGroup.Item key={a.id} disabled>
                <ListGroup.ItemContent className="gap-1">
                  <View className="flex-row items-center gap-2">
                    <ListGroup.ItemTitle>Pacient {a.code ? shortCode(a.code) : `#${a.patient_id}`}</ListGroup.ItemTitle>
                    <Chip size="sm" color={a.active ? 'warning' : 'success'} variant="soft">
                      {a.active ? 'Aktivní' : 'Vyřešeno'}
                    </Chip>
                  </View>
                  <ListGroup.ItemDescription>
                    {a.low_meals != null && a.evaluated_meals != null
                      ? `${a.low_meals}/${a.evaluated_meals} jídel ≤ ${LOW_PERCENT} %`
                      : a.rule ?? 'Nízký příjem'}
                    {a.latest_energy_percent != null ? ` · poslední ${Math.round(a.latest_energy_percent)} %` : ''}
                    {a.event_time_utc ? ` · ${formatDay(a.event_time_utc)} ${formatTime(a.event_time_utc)}` : ''}
                  </ListGroup.ItemDescription>
                </ListGroup.ItemContent>
              </ListGroup.Item>
            ))}
          </ListGroup>
        </View>
      )}
    </View>
  );
}

const CATEGORY_LABELS: Record<string, string> = {
  maso: 'Maso',
  priloha: 'Příloha',
  polevka: 'Polévka',
  zelenina: 'Zelenina',
  pecivo: 'Pečivo',
  ovoce: 'Ovoce',
  balene: 'Balené',
  smisene: 'Smíšené',
  napoj: 'Nápoj',
};

function KitchenSection({ dishes }: { dishes: KitchenWasteDish[] }) {
  if (dishes.length === 0) {
    return <MascotEmpty text="Zatím žádná data o zbytcích pokrmů." />;
  }
  return (
    <View className="gap-3">
      <Typography type="body-sm" color="muted" className="px-1">
        Pokrmy seřazené podle průměrného podílu zbytků (FHIR IntakeSQL JOIN Kitchen)
      </Typography>
      {dishes.map((d, idx) => {
        const leftPct = d.avg_percent_left == null ? 0 : Math.min(100, Math.max(0, Math.round(d.avg_percent_left)));
        const highWaste = leftPct >= 50;
        const proteinLost =
          d.served_protein_g != null && d.avg_percent_left != null
            ? Math.round(((d.served_protein_g * d.avg_percent_left) / 100) * 10) / 10
            : null;
        return (
          <Card key={`${d.dish}-${idx}`}>
            <Card.Body className="gap-2">
              <View className="flex-row items-start justify-between gap-2">
                <Card.Title className="flex-1">{dishName(d.dish)}</Card.Title>
                {d.category && (
                  <Chip size="sm" variant="soft">
                    {CATEGORY_LABELS[d.category] ?? d.category}
                  </Chip>
                )}
              </View>
              <View className="flex-row items-baseline justify-between gap-2">
                <Typography weight="bold" className={highWaste ? 'text-warning' : undefined}>
                  {leftPct} % zbývá
                </Typography>
                <Typography type="body-xs" color="muted">
                  Porcí: {d.meals_observed}
                  {proteinLost != null && proteinLost > 0 ? ` · ztráta ≈ ${proteinLost} g B` : ''}
                </Typography>
              </View>
              <View className="h-1.5 overflow-hidden rounded-full bg-surface-secondary">
                <View className={`h-1.5 ${highWaste ? 'bg-warning' : 'bg-accent'}`} style={{ width: `${leftPct}%` }} />
              </View>
            </Card.Body>
          </Card>
        );
      })}
    </View>
  );
}
