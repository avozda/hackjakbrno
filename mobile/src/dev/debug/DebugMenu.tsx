import { Button, Card, ListGroup, Spinner, Typography } from 'heroui-native';
import { useState, type ReactNode } from 'react';
import { DevSettings, Modal, Alert as NativeAlert, Pressable, ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { loadRole, type Role } from '../../storage';
import { DEBUG_ACTIONS, type DebugAction, type DebugContext } from './actions';

// Development-only debug menu: a thin orange strip on the left edge (above the footer) opens a sheet with the actions in
// actions.ts. Long-press the tab to hide it until the next reload.
// Remove: delete src/dev/debug/ and the <DebugMenu /> line in App.tsx.
export function DebugMenu() {
  const [open, setOpen] = useState(false);
  const [hidden, setHidden] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [output, setOutput] = useState<ReactNode>(null);
  const [role, setRole] = useState<Role | null>(null);
  const insets = useSafeAreaInsets();

  if (!__DEV__ || hidden) return null;

  const ctx: DebugContext = { role, close: () => setOpen(false) };
  const actions = DEBUG_ACTIONS.filter((a) => !a.when || a.when(ctx));
  const sections = [...new Set(actions.map((a) => a.section))];

  function show() {
    setOutput(null);
    loadRole()
      .catch(() => null)
      .then((r) => {
        setRole(r);
        setOpen(true);
      });
  }

  async function run(action: DebugAction) {
    setBusy(action.title);
    setOutput(null);
    try {
      const result = await action.run(ctx);
      if (action.reload) {
        setOpen(false);
        DevSettings.reload();
        return;
      }
      if (result !== undefined) setOutput(result);
    } catch (e) {
      setOutput(`Chyba: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy(null);
    }
  }

  function press(action: DebugAction) {
    if (busy) return;
    if (!action.confirm) return void run(action);
    NativeAlert.alert(action.title, action.confirm, [
      { text: 'Zrušit', style: 'cancel' },
      { text: 'Ano', style: 'destructive', onPress: () => void run(action) },
    ]);
  }

  return (
    <>
      <Pressable
        onPress={show}
        onLongPress={() => setHidden(true)}
        accessibilityLabel="Debug menu"
        hitSlop={12}
        className="absolute left-0 h-10 w-1.5 rounded-r-full bg-warning opacity-70"
        style={{ bottom: insets.bottom + 120 }}
      >
      </Pressable>
      <Modal visible={open} animationType="slide" presentationStyle="pageSheet" onRequestClose={() => setOpen(false)}>
        <View className="flex-1 bg-background">
          <View className="flex-row items-center justify-between border-b border-border px-4 py-3">
            <Typography type="h5" weight="bold">
              Debug
            </Typography>
            <Button variant="ghost" size="sm" onPress={() => setOpen(false)}>
              <Button.Label>Zavřít</Button.Label>
            </Button>
          </View>
          <ScrollView contentContainerClassName="gap-4 p-4" contentContainerStyle={{ paddingBottom: insets.bottom + 24 }}>
            {sections.map((section) => (
              <View key={section} className="gap-2">
                <Typography type="body-sm" weight="semibold" className="text-muted">
                  {section}
                </Typography>
                <ListGroup>
                  {actions.filter((a) => a.section === section).map((action) => (
                    <ListGroup.Item key={action.title} onPress={() => press(action)} disabled={!!busy}>
                      <ListGroup.ItemContent>
                        <ListGroup.ItemTitle>{action.title}</ListGroup.ItemTitle>
                        {action.description && <ListGroup.ItemDescription>{action.description}</ListGroup.ItemDescription>}
                      </ListGroup.ItemContent>
                      <ListGroup.ItemSuffix>{busy === action.title ? <Spinner size="sm" /> : undefined}</ListGroup.ItemSuffix>
                    </ListGroup.Item>
                  ))}
                </ListGroup>
              </View>
            ))}
            {output != null && (
              <Card>
                <Card.Body>
                  {typeof output === 'string' ? (
                    <Typography type="body-xs" selectable>
                      {output}
                    </Typography>
                  ) : (
                    output
                  )}
                </Card.Body>
              </Card>
            )}
          </ScrollView>
        </View>
      </Modal>
    </>
  );
}
