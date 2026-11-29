import * as Haptics from 'expo-haptics';
import { Button, Dialog, Typography } from 'heroui-native';
import { useEffect, useState } from 'react';
import { Image, Pressable, View, type ImageSourcePropType } from 'react-native';

import { t } from './i18n';
import { Icon, type IconName } from './icons';

// The app's own choice and confirm dialog, in place of the system alert: it looks the same on
// iOS and on any Android phone, and each option can carry a picture or an icon, so the nurse or
// patient can pick by association (the before photo, a tray, a bin) rather than by reading.
// Promise based like Alert.alert: `choose(...)` resolves to the picked value or null (cancel).

export type Choice<T> = {
  value: T;
  label: string;
  description?: string;
  image?: ImageSourcePropType | string; // a photo (uri) or a bundled picture
  icon?: IconName;
  tone?: 'default' | 'primary' | 'danger';
};

type Request = {
  title: string;
  message?: string;
  choices: Choice<unknown>[];
  cancelLabel?: string | null; // null: no cancel button (a plain notice)
  resolve: (value: unknown) => void;
};

let show: ((r: Request) => void) | null = null;

export function choose<T>(title: string, choices: Choice<T>[], opts: { message?: string; cancelLabel?: string | null } = {}): Promise<T | null> {
  return new Promise((resolve) => {
    if (!show) return resolve(null);
    show({ title, message: opts.message, choices: choices as Choice<unknown>[], cancelLabel: opts.cancelLabel, resolve: resolve as (v: unknown) => void });
  });
}

// A yes/no question; true when confirmed.
export async function confirm(title: string, message: string, label: string, tone: 'primary' | 'danger' = 'primary', icon?: IconName): Promise<boolean> {
  return (await choose(title, [{ value: true, label, tone, icon }], { message })) === true;
}

// A message with one OK button (errors).
export async function notify(title: string, message?: string): Promise<void> {
  await choose(title, [{ value: true, label: t('common.ok'), tone: 'primary' }], { message, cancelLabel: null });
}

// Mounted once in App.tsx.
export function ChoiceHost() {
  const [request, setRequest] = useState<Request | null>(null);
  useEffect(() => {
    // A new question replaces an open one; the old one counts as cancelled, so its promise settles.
    show = (r) =>
      setRequest((old) => {
        old?.resolve(null);
        return r;
      });
    return () => {
      show = null;
    };
  }, []);

  function finish(value: unknown) {
    request?.resolve(value);
    setRequest(null);
  }

  return (
    <Dialog isOpen={!!request} onOpenChange={(open) => !open && finish(null)}>
      <Dialog.Portal>
        <Dialog.Overlay />
        <Dialog.Content>
          {request && (
            <View className="gap-4">
              <View className="gap-1">
                <Dialog.Title>{request.title}</Dialog.Title>
                {request.message && <Dialog.Description>{request.message}</Dialog.Description>}
              </View>
              <View className="gap-2">
                {request.choices.map((c, i) => (
                  <ChoiceRow
                    key={i}
                    choice={c}
                    onPress={() => {
                      Haptics.selectionAsync().catch(() => undefined);
                      finish(c.value);
                    }}
                  />
                ))}
              </View>
              {request.cancelLabel !== null && (
                <Button variant="ghost" onPress={() => finish(null)}>
                  {request.cancelLabel ?? t('common.cancel')}
                </Button>
              )}
            </View>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog>
  );
}

function ChoiceRow({ choice, onPress }: { choice: Choice<unknown>; onPress: () => void }) {
  const tone = choice.tone ?? 'default';
  const frame = tone === 'primary' ? 'border-accent bg-accent/10' : tone === 'danger' ? 'border-danger/40 bg-danger/10' : 'border-border bg-surface';
  const visual = choice.image ? (
    <Image source={typeof choice.image === 'string' ? { uri: choice.image } : choice.image} className="size-14 rounded-xl bg-surface-secondary" />
  ) : choice.icon ? (
    <View className={`size-11 items-center justify-center rounded-full ${tone === 'danger' ? 'bg-danger/15' : tone === 'primary' ? 'bg-accent' : 'bg-surface-secondary'}`}>
      <Icon name={choice.icon} tone={tone === 'danger' ? 'danger' : tone === 'primary' ? 'accent-foreground' : 'foreground'} />
    </View>
  ) : null;
  // A lone confirm button needs no card around it.
  if (!visual && !choice.description) {
    return (
      <Button size="lg" variant={tone === 'danger' ? 'danger' : tone === 'primary' ? 'primary' : 'secondary'} onPress={onPress}>
        {choice.label}
      </Button>
    );
  }
  return (
    <Pressable onPress={onPress} accessibilityRole="button" accessibilityLabel={choice.description ? `${choice.label}, ${choice.description}` : choice.label}>
      <View className={`min-h-16 flex-row items-center gap-3 rounded-2xl border-2 p-3 ${frame}`}>
        {visual}
        <View className="flex-1 gap-0.5">
          <Typography weight="semibold" className={tone === 'danger' ? 'text-danger' : undefined}>
            {choice.label}
          </Typography>
          {choice.description && (
            <Typography type="body-sm" color="muted">
              {choice.description}
            </Typography>
          )}
        </View>
      </View>
    </Pressable>
  );
}
