import './global.css';

import { StatusBar } from 'expo-status-bar';
import { HeroUINativeProvider, Spinner } from 'heroui-native';
import { useEffect, useState, type ReactNode } from 'react';
import { View } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { DevBridge } from './src/dev/DevBridge';
import { NurseApp } from './src/nurse/NurseApp';
import { PatientApp } from './src/patient/PatientApp';
import { RoleScreen } from './src/RoleScreen';
import { loadRole, saveRole, type Role } from './src/storage';
import { TrayCameraHost } from './src/TrayCameraModal';

// Two views of one app: the nurse (intake, warnings, review) and the patient (photos only).
// The chosen view is remembered on the phone.
export default function App() {
  const [role, setRole] = useState<Role | null | undefined>(undefined);

  useEffect(() => {
    loadRole()
      .then(setRole)
      .catch(() => setRole(null));
  }, []);

  function choose(next: Role | null) {
    setRole(next);
    saveRole(next).catch((e) => console.warn('saving role failed', e));
  }

  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <SafeAreaProvider>
        <HeroUINativeProvider>
          {/* DevBridge: development-only screenshot bridge to the PC (src/dev). */}
          <Shell>
            {role === undefined ? (
              <View className="flex-1 items-center justify-center bg-background">
                <Spinner />
              </View>
            ) : role === 'nurse' ? (
              <NurseApp onSwitchRole={() => choose(null)} />
            ) : role === 'patient' ? (
              <PatientApp onSwitchRole={() => choose(null)} />
            ) : (
              <RoleScreen onChoose={choose} />
            )}
          </Shell>
          <TrayCameraHost />
          <StatusBar style="auto" />
        </HeroUINativeProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}

function Shell({ children }: { children: ReactNode }) {
  return __DEV__ ? <DevBridge>{children}</DevBridge> : <>{children}</>;
}
