import { Button, Typography } from 'heroui-native';
import type { ReactNode } from 'react';
import { ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Icon } from './icons';

type TopBarProps = {
  title?: string; // shown next to a back arrow; without it the bar shows the porce. wordmark
  onBack?: () => void;
  right?: ReactNode;
};

export function TopBar({ title, onBack, right }: TopBarProps) {
  const insets = useSafeAreaInsets();
  return (
    <View className="flex-row items-center gap-1 border-b border-border bg-surface px-2 pb-2" style={{ paddingTop: insets.top + 6 }}>
      {onBack ? (
        <Button variant="ghost" isIconOnly onPress={onBack} accessibilityLabel="Zpět">
          <Icon name="back" size={22} />
        </Button>
      ) : (
        <Typography type="h5" weight="bold" className="px-2 py-2 text-accent">
          porce.
        </Typography>
      )}
      <View className="flex-1">
        {title && (
          <Typography type="body" weight="semibold" truncate>
            {title}
          </Typography>
        )}
      </View>
      {right}
    </View>
  );
}

type PageProps = { children: ReactNode; footer?: ReactNode; scroll?: boolean };

// Content area below a TopBar: scrolls by default, optional pinned footer (main action).
export function Page({ children, footer, scroll = true }: PageProps) {
  const insets = useSafeAreaInsets();
  const body = <View className="gap-3 p-4">{children}</View>;
  return (
    <View className="flex-1 bg-background">
      {scroll ? <ScrollView className="flex-1">{body}</ScrollView> : <View className="flex-1">{body}</View>}
      {footer && (
        <View className="gap-2 border-t border-border bg-background px-4 pt-3" style={{ paddingBottom: insets.bottom + 12 }}>
          {footer}
        </View>
      )}
    </View>
  );
}
