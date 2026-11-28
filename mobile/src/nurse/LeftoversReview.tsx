import { Button, Card, Chip, Description, FieldError, Input, Label, TextField, Typography } from 'heroui-native';
import { useMemo, useState } from 'react';
import { Pressable, View } from 'react-native';

import type { LeftoverItem, LeftoverResult, Recipe } from '../api';
import { Notice } from '../layout';
import { dishName } from '../text';
import { KJ_PER_KCAL, LOW_PERCENT } from './intake';

// Estimate per item as eaten / served grams (ml for soups). Tapping an item opens a number field
// for the eaten amount; it is converted back to the fraction the server stores. Items without a
// known portion (fruit, older results) are corrected in % instead.
type Props = {
  result: LeftoverResult;
  recipes: Recipe[];
  busy: boolean;
  onConfirm?: (fractionsLeft: number[]) => void; // undefined once saved
};

const round = (n: number) => Math.round(n);

export function LeftoversReview({ result, recipes, busy, onConfirm }: Props) {
  const [left, setLeft] = useState<number[]>(() => result.items.map((i) => i.fraction_left));
  const [edited, setEdited] = useState<boolean[]>(() => result.items.map(() => false));
  const [open, setOpen] = useState<number | null>(null);
  const [draft, setDraft] = useState('');
  const [draftError, setDraftError] = useState<string | null>(null);
  const confirmed = !onConfirm || !!result.confirmed;

  const totals = useMemo(() => {
    let kj = 0;
    let protein = 0;
    let servedKj = 0;
    recipes.forEach((r, i) => {
      const eaten = 1 - (left[i] ?? 1);
      kj += r.energy_kj * eaten;
      protein += r.protein_g * eaten;
      servedKj += r.energy_kj;
    });
    return { kcal: round(kj / KJ_PER_KCAL), protein: Math.round(protein * 10) / 10, pct: servedKj ? round((100 * kj) / servedKj) : null };
  }, [left, recipes]);

  const unsure = result.items.filter((item, i) => item.confidence === 'low' && !edited[i]).length;

  function startEdit(i: number, item: LeftoverItem) {
    if (open === i) return setOpen(null);
    const eaten = 1 - (left[i] ?? 1);
    setDraft(String(item.portion ? round(eaten * item.portion.amount) : round(eaten * 100)));
    setDraftError(null);
    setOpen(i);
  }

  function apply(i: number, item: LeftoverItem) {
    const value = Number(draft.replace(',', '.'));
    const max = item.portion ? item.portion.amount : 100;
    const unit = item.portion ? item.portion.unit : '%';
    // Say what is wrong instead of silently ignoring or clamping the number.
    if (draft.trim() === '' || !Number.isFinite(value) || value < 0) return setDraftError('Zadejte číslo.');
    if (value > max) return setDraftError(`Nejvíc ${round(max)} ${unit}.`);
    const eaten = value / max;
    setLeft((prev) => prev.map((v, j) => (j === i ? Math.round((1 - eaten) * 1000) / 1000 : v)));
    setEdited((prev) => prev.map((v, j) => v || j === i));
    setOpen(null);
  }

  return (
    <View className="gap-3">
      <Chip variant="soft" color={confirmed ? 'success' : 'accent'} className="self-start">
        {confirmed ? 'Potvrzeno' : 'Odhad · potvrďte'}
      </Chip>

      {!confirmed && unsure > 0 && (
        <Notice status="warning">{unsure === 1 ? '1 položka k ověření' : `Položek k ověření: ${unsure}`}</Notice>
      )}

      {result.items.map((item, i) => {
        const eaten = 1 - (left[i] ?? 1);
        const low = item.confidence === 'low' && !edited[i] && !confirmed;
        const portion = item.portion ?? null;
        return (
          <Card key={item.index} className={low ? 'border border-warning' : undefined}>
            <Pressable
              disabled={confirmed}
              onPress={() => startEdit(i, item)}
              accessibilityRole="button"
              accessibilityLabel={`${dishName(item.name)}, upravit snědené množství`}
            >
              <Card.Body className="gap-2">
                <View className="flex-row items-start justify-between gap-2">
                  <Card.Title className="flex-1">{dishName(item.name)}</Card.Title>
                  {low && (
                    <Chip size="sm" color="warning" variant="soft">
                      Ověřit
                    </Chip>
                  )}
                  {edited[i] && !confirmed && (
                    <Chip size="sm" variant="soft">
                      Upraveno
                    </Chip>
                  )}
                </View>
                <View className="flex-row items-baseline justify-between gap-2">
                <Typography>
                  {portion ? (
                    <>
                      <Typography weight="bold">
                        {round(eaten * portion.amount)} {portion.unit}
                      </Typography>
                      <Typography color="muted">
                        {' '}
                        z {round(portion.amount)} {portion.unit}
                      </Typography>
                    </>
                  ) : (
                    <Typography weight="bold">{round(eaten * 100)} % snědeno</Typography>
                  )}
                </Typography>
                {!confirmed && (
                  <Typography type="body-sm" weight="semibold" className="text-accent">
                    {open === i ? 'Zavřít' : 'Upravit'}
                  </Typography>
                )}
                </View>
                <View className="h-1.5 overflow-hidden rounded-full bg-surface-secondary">
                  <View className={`h-1.5 ${low ? 'bg-warning' : 'bg-muted'}`} style={{ width: `${round(eaten * 100)}%` }} />
                </View>
              </Card.Body>
            </Pressable>
            {open === i && !confirmed && (
              <Card.Footer className="items-end gap-2">
                <TextField className="flex-1" isInvalid={!!draftError}>
                  <Label>{portion ? `Snědeno (${portion.unit})` : 'Snědeno (%)'}</Label>
                  <Input
                    value={draft}
                    onChangeText={(t) => {
                      setDraft(t);
                      setDraftError(null);
                    }}
                    keyboardType="numeric"
                    autoFocus
                    selectTextOnFocus
                    returnKeyType="done"
                    onSubmitEditing={() => apply(i, item)}
                  />
                  {draftError ? (
                    <FieldError>{draftError}</FieldError>
                  ) : (
                    <Description>{portion ? `Porce ${round(portion.amount)} ${portion.unit}` : 'Gramáž porce není známá'}</Description>
                  )}
                </TextField>
                <Button onPress={() => apply(i, item)}>Uložit</Button>
              </Card.Footer>
            )}
          </Card>
        );
      })}

      <Card>
        <Card.Body className="gap-1">
          <Card.Description>{confirmed ? 'Přijatá energie' : 'Odhad přijaté energie'}</Card.Description>
          {totals.pct === null ? (
            <Typography color="muted">Bez receptury nelze spočítat.</Typography>
          ) : (
            <>
              <Typography type="h3" weight="bold" className="text-accent">
                {confirmed ? '' : '≈ '}
                {totals.kcal} kcal
              </Typography>
              <Typography color="muted">
                {totals.protein} g bílkovin · {totals.pct} % podané energie
              </Typography>
              {totals.pct <= LOW_PERCENT && (
                <Chip size="sm" color="warning" variant="soft" className="mt-1 self-start">
                  Pod {LOW_PERCENT} %
                </Chip>
              )}
            </>
          )}
        </Card.Body>
      </Card>

      {onConfirm && !result.confirmed && (
        <Button size="lg" isDisabled={busy} onPress={() => onConfirm(left)}>
          Potvrdit a uložit
        </Button>
      )}
    </View>
  );
}
