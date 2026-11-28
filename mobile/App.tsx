import './global.css';

import { StatusBar } from 'expo-status-bar';
import { HeroUINativeProvider } from 'heroui-native';
import { useEffect, useState, type ComponentType, type ReactNode } from 'react';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { EdgeSwipeBack } from './src/backGesture';
import { useDebugHook } from './src/dev/debug/hooks';
import { NurseApp } from './src/nurse/NurseApp';
import { PatientApp } from './src/patient/PatientApp';
import { loadLang, useLang } from './src/i18n';
import { IntroScreen } from './src/IntroScreen';
import { LanguageScreen } from './src/LanguagePicker';
import { MascotLoading } from './src/Mascot';
import { ScreenMotion } from './src/motion';
import { RoleScreen } from './src/RoleScreen';
import { loadIntroSeen, loadRole, saveIntroSeen, saveRole, type Role } from './src/storage';
import { TrayCameraHost } from './src/TrayCameraModal';
import { ChoiceHost } from './src/ChoiceDialog';

// Development tools (debug menu, screenshot bridge, sample screens) load only in development
// builds: with __DEV__ false Metro folds these requires away, so they are not in a release bundle.
/* eslint-disable @typescript-eslint/no-require-imports */
const DevBridge: ComponentType<{ children: ReactNode }> | null = __DEV__ ? require('./src/dev/DevBridge').DevBridge : null;
const DebugMenu: ComponentType | null = __DEV__ ? require('./src/dev/debug/DebugMenu').DebugMenu : null;
/* eslint-enable @typescript-eslint/no-require-imports */

// Two views of one app: the nurse (intake, warnings, review) and the patient (photos only).
// The chosen view is remembered on the phone.
export default function App() {
  const [role, setRole] = useState<Role | null | undefined>(undefined);
  const [introSeen, setIntroSeen] = useState<boolean | undefined>(undefined);
  const [langChosen, setLangChosen] = useState<boolean | undefined>(undefined);
  useLang(); // a language change re-renders the whole tree with the new texts
  const [epoch, setEpoch] = useState(0); // bumped by the debug menu: re-read storage, remount the views
  useDebugHook('restart', () => {
    setRole(undefined);
    setEpoch((e) => e + 1);
  });

  useEffect(() => {
    // Both values arrive together, so neither the intro nor the role screen flashes.
    Promise.all([loadRole().catch(() => null), loadIntroSeen().catch(() => false), loadLang()]).then(([r, seen, lang]) => {
      setLangChosen(lang !== null);
      setRole(r);
      setIntroSeen(seen || r !== null); // phones that already picked a role skip the intro
    });
  }, [epoch]);

  function finishIntro() {
    setIntroSeen(true);
    saveIntroSeen().catch((e) => console.warn('saving intro failed', e));
  }

  function choose(next: Role | null) {
    setRole(next);
    saveRole(next).catch((e) => console.warn('saving role failed', e));
  }

  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <SafeAreaProvider>
        <HeroUINativeProvider>
          {/* DevBridge: development-only screenshot bridge to the PC (src/dev). */}
          <EdgeSwipeBack>
            <Shell key={epoch}>
              {role === undefined || introSeen === undefined || langChosen === undefined ? (
                <MascotLoading />
              ) : !langChosen ? (
                <ScreenMotion id="lang" depth={0}>
                  <LanguageScreen onDone={() => setLangChosen(true)} />
                </ScreenMotion>
              ) : role === 'nurse' ? (
                <ScreenMotion id="nurse" depth={3}>
                  <NurseApp onSwitchRole={() => choose(null)} />
                </ScreenMotion>
              ) : role === 'patient' ? (
                <ScreenMotion id="patient" depth={3}>
                  <PatientApp onSwitchRole={() => choose(null)} />
                </ScreenMotion>
              ) : !introSeen ? (
                <ScreenMotion id="intro" depth={1}>
                  <IntroScreen onDone={finishIntro} />
                </ScreenMotion>
              ) : (
                <ScreenMotion id="role" depth={2}>
                  <RoleScreen onChoose={choose} />
                </ScreenMotion>
              )}
            </Shell>
          </EdgeSwipeBack>
          <TrayCameraHost />
          <ChoiceHost />
          {DebugMenu && <DebugMenu />}
          <StatusBar style="auto" />
        </HeroUINativeProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}

function Shell({ children }: { children: ReactNode }) {
  return DevBridge ? <DevBridge>{children}</DevBridge> : <>{children}</>;
}
