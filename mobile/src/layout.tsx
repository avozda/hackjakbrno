import { Alert, Button, Typography } from 'heroui-native';
import type { ReactNode, Ref } from 'react';
import { KeyboardAvoidingView, Platform, RefreshControl, ScrollView, View, type ScrollViewInstance } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useBackGesture } from './backGesture';
import { t } from './i18n';
import { Icon } from './icons';
import { MascotDot } from './Mascot';

type TopBarProps = {
  title?: string; // shown next to a back arrow; without it the bar shows the porce. wordmark (the dot is the mascot)
  onBack?: () => void;
  right?: ReactNode;
};

export function TopBar({ title, onBack, right }: TopBarProps) {
  const insets = useSafeAreaInsets();
  useBackGesture(onBack);
  return (
    <View className="flex-row items-center gap-1 border-b border-border bg-surface px-2 pb-2" style={{ paddingTop: insets.top + 6 }}>
      {onBack ? (
        <Button variant="ghost" isIconOnly onPress={onBack} accessibilityLabel={t('common.back')}>
          <Icon name="back" size={22} />
        </Button>
      ) : (
        <View className="flex-row items-baseline gap-0.5 px-2 py-2" accessible accessibilityLabel="porce">
          <Typography type="h5" weight="bold" className="text-accent">
            porce
          </Typography>
          <MascotDot />
        </View>
      )}
      <View className="flex-1">
        {title && (
          <Typography type="body" weight="semibold" truncate>
            {title}
          </Typography>
        )}
      </View>
      {right && <View className="justify-center self-center pr-2">{right}</View>}
    </View>
  );
}

type PageProps = {
  children: ReactNode;
  footer?: ReactNode;
  scroll?: boolean;
  refreshing?: boolean;
  onRefresh?: () => void; // enables pull to refresh
  scrollRef?: Ref<ScrollViewInstance>; // lets a screen scroll to something (e.g. the next item to check)
};

// Content area below a TopBar: scrolls by default, optional pinned footer (main action).
// Keeps focused inputs above the keyboard and lets buttons work while it is open.
export function Page({ children, footer, scroll = true, refreshing = false, onRefresh, scrollRef }: PageProps) {
  const insets = useSafeAreaInsets();
  const body = <View className="gap-3 p-4">{children}</View>;
  return (
    <KeyboardAvoidingView className="flex-1 bg-background" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      {scroll ? (
        <ScrollView
          ref={scrollRef}
          className="flex-1"
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode="on-drag"
          refreshControl={onRefresh ? <RefreshControl refreshing={refreshing} onRefresh={onRefresh} /> : undefined}
        >
          {body}
        </ScrollView>
      ) : (
        <View className="flex-1">{body}</View>
      )}
      {footer && (
        <View className="gap-2 border-t border-border bg-background px-4 pt-3" style={{ paddingBottom: insets.bottom + 12 }}>
          {footer}
        </View>
      )}
    </KeyboardAvoidingView>
  );
}

// One-line status message (errors, heads-ups). Keep the text short.
// Plain status icon, no mascot: a screen shows Porcík at most once, and a notice can sit on any screen.
export function Notice({ status, children }: { status: 'danger' | 'warning' | 'success' | 'default'; children: string }) {
  return (
    <Alert status={status} className={status === 'warning' ? 'border border-warning/40 bg-warning/20' : undefined}>
      <Alert.Indicator />
      <Alert.Content>
        <Alert.Title>{children}</Alert.Title>
      </Alert.Content>
    </Alert>
  );
}
