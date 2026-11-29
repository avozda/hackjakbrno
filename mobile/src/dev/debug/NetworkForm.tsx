import { Chip, Typography } from 'heroui-native';
import { useState } from 'react';
import { View } from 'react-native';

import { getNetMode, NET_MODES, setNetMode, type NetMode } from '../netSim';

// Pick how the api network behaves until the app restarts (or 'Normální').
export function NetworkForm() {
  const [mode, setMode] = useState<NetMode>(getNetMode());
  return (
    <View className="gap-3">
      <Typography type="body-sm" color="muted">
        Platí pro volání api (ne pro načítání obrázků), do restartu appky. Pak zkus focení, kontrolu, seznam pacientů.
      </Typography>
      <View className="flex-row flex-wrap gap-2">
        {(Object.keys(NET_MODES) as NetMode[]).map((m) => (
          <Chip
            key={m}
            variant={m === mode ? 'primary' : 'secondary'}
            color={m === mode ? 'accent' : 'default'}
            onPress={() => {
              setNetMode(m);
              setMode(m);
            }}
          >
            {NET_MODES[m]}
          </Chip>
        ))}
      </View>
    </View>
  );
}
