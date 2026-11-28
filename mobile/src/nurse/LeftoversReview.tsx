import { Button, Card, Chip, Input, TextField, Typography } from 'heroui-native';
import { useMemo, useState, type ReactNode } from 'react';
import { Pressable, View } from 'react-native';

import type { LeftoverItem, LeftoverResult, Recipe } from '../api';
import { t } from '../i18n';
import { Icon } from '../icons';
import { Notice } from '../layout';
import { dishName } from '../text';
import { AmountSlider } from './AmountSlider';
import { KJ_PER_KCAL, LOW_PERCENT } from './intake';

// Estimate per item as eaten / served grams (ml for soups). Tapping an item opens its editor: a slider
// (slow drag = gram by gram) and a number field for an exact value; it is converted back to the fraction the server stores. Items without a
// known portion (fruit, older results) are corrected in % instead.
type Props = {
  result: LeftoverResult;
  recipes: Recipe[];
  busy: boolean;
  onConfirm?: (fractionsLeft: number[]) => void; // undefined once saved
  initialOpen?: number; // item whose editor starts open (dev gallery)
  hideTotals?: boolean; // the caller shows the full nutrient card instead
  summary?: ReactNode; // shown between the status chip and the items (e.g. the nutrient card)
};

const round = (n: number) => Math.round(n);

export function LeftoversReview({ result, recipes, busy, onConfirm, initialOpen, hideTotals, summary }: Props) {
  const [left, setLeft] = useState<number[]>(() => result.items.map((i) => i.fraction_left));
  const [edited, setEdited] = useState<boolean[]>(() => result.items.map(() => false));
  const [open, setOpen] = useState<number | null>(initialOpen ?? null);
  const [draft, setDraft] = useState(() => {
    const item = initialOpen != null ? result.items[initialOpen] : undefined;
    return item ? String(Math.round((1 - item.fraction_left) * (item.portion?.amount ?? 100))) : '';
  });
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

  // The editor applies changes as they are made, so the bar and the totals follow along.
  function setAmount(i: number, item: LeftoverItem, value: number) {
    const max = item.portion ? item.portion.amount : 100;
    const clamped = Math.max(0, Math.min(max, value));
    setLeft((prev) => prev.map((v, j) => (j === i ? 1 - clamped / max : v))); // exact: rounding here made +/- stick
    setEdited((prev) => prev.map((v, j) => v || j === i));
    setDraft(String(round(clamped)));
    setDraftError(null);
  }

  function nudge(i: number, item: LeftoverItem, direction: 1 | -1) {
    const max = item.portion ? item.portion.amount : 100;
    const step = max >= 100 ? 10 : 5;
    const current = Math.round((1 - (left[i] ?? 1)) * max * 100) / 100; // grams, free of float noise
    // snap to the step grid so repeated taps give round numbers
    const next = direction > 0 ? Math.floor(current / step + 1e-6) * step + step : Math.ceil(current / step - 1e-6) * step - step;
    setAmount(i, item, next);
  }

  function type(i: number, item: LeftoverItem, text: string) {
    setDraft(text);
    const max = item.portion ? item.portion.amount : 100;
    const unit = item.portion ? item.portion.unit : '%';
    const value = Number(text.replace(',', '.'));
    // Say what is wrong instead of silently ignoring or clamping the number.
    if (text.trim() === '' || !Number.isFinite(value) || value < 0) return setDraftError(t('leftovers.enterNumber'));
    if (value > max) return setDraftError(t('leftovers.max', { max: round(max), unit }));
    setDraftError(null);
    setLeft((prev) => prev.map((v, j) => (j === i ? 1 - value / max : v)));
    setEdited((prev) => prev.map((v, j) => v || j === i));
  }

  return (
    <View className="gap-3">
      <Chip variant="soft" color={confirmed ? 'success' : 'accent'} className="self-start">
        {confirmed ? t('common.confirmed') : t('leftovers.estimate')}
      </Chip>

      {summary}

      {!confirmed && unsure > 0 && (
        <Notice status="warning">{unsure === 1 ? t('leftovers.toCheckOne') : t('leftovers.toCheckMany', { n: unsure })}</Notice>
      )}

      {result.items.map((item, i) => {
        const eaten = 1 - (left[i] ?? 1);
        const low = item.confidence === 'low' && !edited[i] && !confirmed;
        const portion = item.portion ?? null;
        const max = portion ? portion.amount : 100;
        const unit = portion ? portion.unit : '%';
        return (
          <Card key={item.index} className={low ? 'border border-warning' : undefined}>
            <Pressable
              disabled={confirmed}
              onPress={() => startEdit(i, item)}
              accessibilityRole="button"
              accessibilityLabel={t('leftovers.editA11y', { dish: dishName(item.name) })}
            >
              <Card.Body className="gap-2">
                <View className="flex-row items-start justify-between gap-2">
                  <Card.Title className="flex-1">{dishName(item.name)}</Card.Title>
                  {low && (
                    <Chip size="sm" color="warning" variant="soft">
                      {t('leftovers.verify')}
                    </Chip>
                  )}
                  {edited[i] && !confirmed && (
                    <Chip size="sm" variant="soft">
                      {t('leftovers.edited')}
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
                        {t('common.of', { amount: round(portion.amount), unit: portion.unit })}
                      </Typography>
                    </>
                  ) : (
                    <Typography weight="bold">{t('leftovers.percentEaten', { percent: round(eaten * 100) })}</Typography>
                  )}
                </Typography>
                {!confirmed && (
                  <Typography type="body-sm" weight="semibold" className="text-accent">
                    {open === i ? t('common.close') : t('leftovers.edit')}
                  </Typography>
                )}
                </View>
                {(confirmed || open !== i) && (
                  <View className="h-1.5 overflow-hidden rounded-full bg-surface-secondary">
                    <View className="h-1.5 bg-accent" style={{ width: `${round(eaten * 100)}%` }} />
                  </View>
                )}
              </Card.Body>
            </Pressable>
            {open === i && !confirmed && (
              <AmountSlider
                value={eaten * max}
                max={max}
                onChange={(v) => setAmount(i, item, v)}
                label={t('leftovers.sliderA11y', { dish: dishName(item.name), unit })}
              />
            )}
            {open === i && !confirmed && (
              <View className="gap-3 pt-4">
                <View className="flex-row items-center gap-3">
                  <Button variant="secondary" size="lg" isIconOnly onPress={() => nudge(i, item, -1)} accessibilityLabel={t('leftovers.less')}>
                    <Icon name="minus" size={22} />
                  </Button>
                  <TextField className="flex-1" isInvalid={!!draftError}>
                    <Input
                      value={draft}
                      onChangeText={(t) => type(i, item, t)}
                      keyboardType="numeric"
                      selectTextOnFocus
                      returnKeyType="done"
                      onSubmitEditing={() => setOpen(null)}
                      className="text-center text-2xl font-bold"
                      accessibilityLabel={t('leftovers.inputA11y', { unit })}
                    />
                  </TextField>
                  <Button variant="secondary" size="lg" isIconOnly onPress={() => nudge(i, item, 1)} accessibilityLabel={t('leftovers.more')}>
                    <Icon name="plus" size={22} />
                  </Button>
                </View>
                <Typography type="body-sm" align="center" className={draftError ? 'text-danger' : 'text-muted'}>
                  {draftError ?? (portion ? t('leftovers.eatenOf', { unit, max: round(max) }) : t('leftovers.percentUnknown'))}
                </Typography>
                <View className="flex-row gap-2">
                  <Button variant="secondary" className="flex-1" onPress={() => setAmount(i, item, 0)}>
                    {t('leftovers.none')}
                  </Button>
                  <Button variant="secondary" className="flex-1" onPress={() => setAmount(i, item, max)}>
                    {t('leftovers.all')}
                  </Button>
                  <Button className="flex-1" onPress={() => setOpen(null)}>
                    {t('common.done')}
                  </Button>
                </View>
              </View>
            )}
          </Card>
        );
      })}

      {!hideTotals && (
      <Card>
        <Card.Body className="gap-1">
          <Card.Description>{confirmed ? t('leftovers.intake') : t('leftovers.intakeEstimate')}</Card.Description>
          {totals.pct === null ? (
            <Typography color="muted">{t('leftovers.noRecipe')}</Typography>
          ) : (
            <>
              <Typography type="h3" weight="bold" className="text-accent">
                {confirmed ? '' : '≈ '}
                {totals.kcal} kcal
              </Typography>
              <Typography color="muted">
                {t('leftovers.totalLine', { protein: totals.protein, percent: totals.pct })}
              </Typography>
              {totals.pct <= LOW_PERCENT && (
                <Chip size="sm" color="warning" variant="soft" className="mt-1 self-start">
                  {t('leftovers.below', { percent: LOW_PERCENT })}
                </Chip>
              )}
            </>
          )}
        </Card.Body>
      </Card>
      )}

      {onConfirm && !result.confirmed && (
        <Button size="lg" isDisabled={busy} onPress={() => onConfirm(left)}>
          {t('leftovers.confirm')}
        </Button>
      )}
    </View>
  );
}
