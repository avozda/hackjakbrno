import { Button, ListGroup, Typography } from 'heroui-native';
import { View } from 'react-native';

import { LANGS, setLang, t, tIn, useLang, type Lang } from './i18n';
import { Icon } from './icons';
import { Page, TopBar } from './layout';
import { Mascot } from './Mascot';

// The three languages, each under its own name; the current one is ticked. Picking one switches
// the whole app at once and is kept on the phone.
export function LanguagePicker({ title = true, onPick }: { title?: boolean; onPick?: (lang: Lang) => void }) {
  const current = useLang();
  return (
    <View className="gap-2 pt-2">
      {title && (
        <Typography type="body-sm" weight="semibold" color="muted" accessibilityRole="header" className="px-1">
          {t('lang.setting')}
        </Typography>
      )}
      <ListGroup>
        {LANGS.map((l) => (
          <ListGroup.Item
            key={l.code}
            onPress={() => {
              setLang(l.code);
              onPick?.(l.code);
            }}
            accessibilityRole="radio"
            accessibilityState={{ selected: l.code === current }}
          >
            <ListGroup.ItemContent>
              <ListGroup.ItemTitle>{l.name}</ListGroup.ItemTitle>
            </ListGroup.ItemContent>
            {l.code === current && <Icon name="check" tone="accent" />}
          </ListGroup.Item>
        ))}
      </ListGroup>
    </View>
  );
}

// Very first screen: the language, before the intro. The heading is in all three languages,
// the phone's own one first, since nobody can be expected to read the others yet. A tap only
// selects (the screen switches to that language at once, so the choice can be read); the button
// confirms, so a mis-tap is not carried into the rest of the app.
export function LanguageScreen({ onDone }: { onDone: () => void }) {
  const first = useLang();
  const others = LANGS.filter((l) => l.code !== first).map((l) => tIn(l.code, 'lang.title'));
  return (
    <View className="flex-1 bg-background">
      <TopBar />
      <Page
        footer={
          <Button size="lg" onPress={onDone}>
            {t('lang.continue')}
          </Button>
        }
      >
        <View className="items-center pt-2">
          <Mascot size={96} />
        </View>
        <View className="gap-1">
          <Typography.Heading type="h3">{tIn(first, 'lang.title')}</Typography.Heading>
          <Typography color="muted">{others.join(' · ')}</Typography>
        </View>
        <LanguagePicker title={false} />
      </Page>
    </View>
  );
}
