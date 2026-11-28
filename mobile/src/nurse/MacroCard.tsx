import { Card, Typography } from 'heroui-native';
import { View } from 'react-native';

import type { LeftoverResult } from '../api';
import { Mascot } from '../Mascot';
import { LOW_PERCENT } from './intake';

type Intake = LeftoverResult['intake'];

const ROWS: { label: string; key: 'energy_kcal' | 'protein_g' | 'carbs_g' | 'fat_g'; unit: string }[] = [
  { label: 'Energie', key: 'energy_kcal', unit: 'kcal' },
  { label: 'Bílkoviny', key: 'protein_g', unit: 'g' },
  { label: 'Sacharidy', key: 'carbs_g', unit: 'g' },
  { label: 'Tuky', key: 'fat_g', unit: 'g' },
];

// Eaten vs served for energy and the three macronutrients of one meal.
export function MacroCard({ intake }: { intake: Intake }) {
  // The mascot's rim shows the eaten share of the energy; worried at or under the low-intake line.
  const energy = intake.served.energy_kcal ? (intake.eaten.energy_kcal ?? 0) / intake.served.energy_kcal : null;
  return (
    <Card>
      <Card.Body className="gap-3">
        <View className="flex-row items-center gap-3">
          <View className="flex-1">
            <Card.Title>Živiny</Card.Title>
            <Card.Description>Snědeno z podané porce</Card.Description>
          </View>
          {energy != null && (
            <Mascot mood={energy * 100 <= LOW_PERCENT ? 'worried' : 'happy'} fraction={Math.min(energy, 1)} size={72} />
          )}
        </View>
        {ROWS.map((row) => {
          const eaten = intake.eaten[row.key] ?? 0;
          const served = intake.served[row.key] ?? 0;
          const percent = served ? Math.round((100 * eaten) / served) : null;
          return (
            <View key={row.key} className="gap-1.5">
              <View className="flex-row items-baseline justify-between gap-2">
                <Typography weight="semibold">{row.label}</Typography>
                <Typography>
                  <Typography weight="bold">
                    {Math.round(eaten)} {row.unit}
                  </Typography>
                  <Typography color="muted">
                    {' '}
                    z {Math.round(served)} {row.unit}
                    {percent == null ? '' : ` · ${percent} %`}
                  </Typography>
                </Typography>
              </View>
              <View className="h-1.5 overflow-hidden rounded-full bg-surface-secondary">
                <View className="h-1.5 bg-accent" style={{ width: `${Math.min(percent ?? 0, 100)}%` }} />
              </View>
            </View>
          );
        })}
      </Card.Body>
    </Card>
  );
}
