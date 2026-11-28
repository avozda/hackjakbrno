import { Button, Chip, Typography } from 'heroui-native';
import { useState } from 'react';
import { Pressable, View } from 'react-native';

import type { IntakeMeal } from '../../api';

const MEALS = { Sn: 'Snídaně', Ob: 'Oběd', Ve: 'Večeře' } as const;
const STATUSES = { preliminary: 'Čeká na potvrzení', final: 'Potvrzeno' } as const;

// Phone-only meal for checking the "Moje jídla" list: pick the meal and its state, then add.
export function FakeMealForm({ onAdd }: { onAdd: (meal: IntakeMeal) => void }) {
  const [meal, setMeal] = useState<keyof typeof MEALS>('Ob');
  const [status, setStatus] = useState<keyof typeof STATUSES>('preliminary');
  const [added, setAdded] = useState(0);

  function add() {
    onAdd({
      at: new Date().toISOString(),
      energy_percent: null,
      protein_percent: null,
      status,
      meal,
      before_document_reference_id: `plonk-${Date.now()}`,
      after_document_reference_id: null,
    });
    setAdded((n) => n + 1);
  }

  return (
    <View className="gap-3">
      <Options value={meal} options={MEALS} onChange={setMeal} />
      <Options value={status} options={STATUSES} onChange={setStatus} />
      <Button size="sm" onPress={add}>
        <Button.Label>Přidat</Button.Label>
      </Button>
      {added > 0 && (
        <Typography type="body-xs" color="muted">
          Přidáno: {added}× (zavři menu a podívej se do „Moje jídla“)
        </Typography>
      )}
    </View>
  );
}

function Options<K extends string>({ value, options, onChange }: { value: K; options: Record<K, string>; onChange: (k: K) => void }) {
  return (
    <View className="flex-row flex-wrap gap-2">
      {(Object.keys(options) as K[]).map((k) => (
        <Pressable key={k} onPress={() => onChange(k)} accessibilityRole="radio" accessibilityState={{ selected: k === value }}>
          <Chip size="md" variant={k === value ? 'primary' : 'soft'} color={k === value ? 'accent' : 'default'}>
            {options[k]}
          </Chip>
        </Pressable>
      ))}
    </View>
  );
}
