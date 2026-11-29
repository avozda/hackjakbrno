import { Button, Card, Chip, Input, TextField, Typography } from 'heroui-native';
import { useEffect, useImperativeHandle, useMemo, useRef, useState, type ReactNode, type Ref } from 'react';
import { Pressable, View } from 'react-native';

import type { LeftoverItem, LeftoverResult, Recipe } from '../api';
import { t } from '../i18n';
import { Icon } from '../icons';
import { dishName } from '../text';
import { AmountSlider } from './AmountSlider';
import { intakeBar, KJ_PER_KCAL, LOW_PERCENT } from './intake';

// Estimate per item as eaten / served grams (ml for soups). Tapping an item opens its editor: a slider
// (slow drag = gram by gram) and a number field for an exact value; it is converted back to the fraction the server stores. Items without a
// known portion (fruit, older results) are corrected in % instead.
// The confirm button lives in the screen's pinned footer (ConfirmFooter); the screen reaches the
// list through `handle`: the current values, and "open the next item to check".
export type ReviewHandle = {
  values: () => number[];
  checkNext: () => number | null; // opens the next unsure item, returns its y in the page (to scroll to)
};

type Props = {
  result: LeftoverResult;
  recipes: Recipe[];
  editable?: boolean; // false: a confirmed meal, read only
  initialOpen?: number; // item whose editor starts open (dev gallery)
  hideTotals?: boolean; // the caller shows the full nutrient card instead
  summary?: ReactNode; // shown between the status chip and the items (e.g. the nutrient card)
  handle?: Ref<ReviewHandle>;
  onUnsureChange?: (n: number) => void; // low-confidence items the nurse hasn't looked at yet
};

const round = (n: number) => Math.round(n);

export function LeftoversReview({ result, recipes, editable = false, initialOpen, hideTotals, summary, handle, onUnsureChange }: Props) {
  const [left, setLeft] = useState<number[]>(() => result.items.map((i) => i.fraction_left));
  const [edited, setEdited] = useState<boolean[]>(() => result.items.map(() => false));
  const [seen, setSeen] = useState<boolean[]>(() => result.items.map((_, i) => i === initialOpen)); // opened = checked
  const top = useRef(0); // this list's y in the page
  const rows = useRef<number[]>([]); // each card's y in this list
  const [open, setOpen] = useState<number | null>(initialOpen ?? null);
  const [draft, setDraft] = useState(() => {
    const item = initialOpen != null ? result.items[initialOpen] : undefined;
    return item ? String(Math.round((1 - item.fraction_left) * (item.portion?.amount ?? 100))) : '';
  });
  const [draftError, setDraftError] = useState<string | null>(null);
  const confirmed = !editable; // the caller decides (a saved meal can be reopened to correct it)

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

  const isUnsure = (i: number) => result.items[i].confidence === 'low' && !edited[i] && !seen[i];
  const unsure = confirmed ? 0 : result.items.filter((_, i) => isUnsure(i)).length;
  useEffect(() => {
    onUnsureChange?.(unsure);
  }, [unsure, onUnsureChange]);

  useImperativeHandle(handle, () => ({
    values: () => left,
    checkNext: () => {
      const i = result.items.findIndex((_, j) => isUnsure(j));
      if (i < 0) return null;
      startEdit(i, result.items[i]);
      return top.current + (rows.current[i] ?? 0);
    },
  }));

  function startEdit(i: number, item: LeftoverItem) {
    if (open === i) return setOpen(null);
    setSeen((prev) => prev.map((v, j) => v || j === i));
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
    <View className="gap-3" onLayout={(e) => (top.current = e.nativeEvent.layout.y)}>
      <Chip variant="soft" color={confirmed ? 'success' : 'accent'} className="self-start">
        {confirmed ? t('common.confirmed') : t('leftovers.estimate')}
      </Chip>

      {summary}

      {result.items.map((item, i) => {
        const eaten = 1 - (left[i] ?? 1);
        const low = !confirmed && isUnsure(i);
        const portion = item.portion ?? null;
        const max = portion ? portion.amount : 100;
        const unit = portion ? portion.unit : '%';
        return (
          <View key={item.index} onLayout={(e) => (rows.current[i] = e.nativeEvent.layout.y)}>
          <Card className={low ? 'border border-warning' : undefined}>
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
                        {t('leftovers.eatenOfAmount', { amount: round(portion.amount), unit: portion.unit })}
                      </Typography>
                    </>
                  ) : (
                    <Typography weight="bold">{t('leftovers.percentEaten', { percent: round(eaten * 100) })}</Typography>
                  )}
                </Typography>
                {!confirmed &&
                  (open === i ? (
                    <Typography type="body-sm" weight="semibold" className="text-accent">
                      {t('common.close')}
                    </Typography>
                  ) : (
                    <Icon name="chevron" size={18} tone="muted" />
                  ))}
                </View>
                {(confirmed || open !== i) && (
                  <View className="h-1.5 overflow-hidden rounded-full bg-surface-secondary">
                    <View className={`h-1.5 ${intakeBar(eaten * 100)}`} style={{ width: `${round(eaten * 100)}%` }} />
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
          </View>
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
              <Typography type="h3" weight="bold">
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

    </View>
  );
}

// Pinned footer of a review: while some items still need a look it takes the nurse to the next
// one (scrolls there and opens it); then it confirms.
// `onDecline`: the comparison itself is invalid (e.g. the same photo sent twice), so there is
// nothing to correct: the nurse drops the meal instead of confirming it.
type ConfirmFooterProps = { unsure: number; busy: boolean; onCheck: () => void; onConfirm: () => void; onDecline?: () => void };

export function ConfirmFooter({ unsure, busy, onCheck, onConfirm, onDecline }: ConfirmFooterProps) {
  return (
    <>
      {unsure > 0 ? (
        <Button size="lg" variant="secondary" onPress={onCheck} className="border border-warning">
          {unsure === 1 ? t('leftovers.toCheckOne') : t('leftovers.toCheckMany', { n: unsure })}
        </Button>
      ) : (
        <Button size="lg" isDisabled={busy} onPress={onConfirm}>
          {t('leftovers.confirm')}
        </Button>
      )}
      {onDecline && (
        <Button variant="ghost" size="sm" isDisabled={busy} onPress={onDecline}>
          <Button.Label className="text-danger">{t('review.decline')}</Button.Label>
        </Button>
      )}
    </>
  );
}
