import { StatusBar } from 'expo-status-bar';
import { useState } from 'react';

import type { Patient } from './src/api';
import { HubScreen, type Entry } from './src/HubScreen';
import { PatientScreen, type TrayStage } from './src/PatientScreen';
import { ScanScreen } from './src/ScanScreen';
import type { Tab } from './src/ui';

// Flow (docs/meal-flow-rules.md): Aktivní podnosy -> Nový (scan wristband) -> patient: photo
// before -> back to the list -> patient again: photo after -> leftovers check -> confirm.
type Screen = { name: 'hub' } | { name: 'scan' } | { name: 'patient'; patient: Patient };

const now = () => new Date().toLocaleTimeString('cs-CZ', { hour: '2-digit', minute: '2-digit' });

export default function App() {
  const [screen, setScreen] = useState<Screen>({ name: 'hub' });
  const [tab, setTab] = useState<Tab>('active');
  const [entries, setEntries] = useState<Entry[]>([]);

  function openPatient(patient: Patient) {
    setEntries((all) =>
      all.some((e) => e.patient.patient_id === patient.patient_id)
        ? all
        : [{ patient, stage: 'new', meal: null, time: now() }, ...all],
    );
    setScreen({ name: 'patient', patient });
  }

  function setStage(patientId: string, stage: TrayStage, meal: string | null) {
    setEntries((all) => all.map((e) => (e.patient.patient_id === patientId ? { ...e, stage, meal: meal ?? e.meal } : e)));
  }

  return (
    <>
      {screen.name === 'scan' ? (
        <ScanScreen onPatient={openPatient} onCancel={() => setScreen({ name: 'hub' })} />
      ) : screen.name === 'patient' ? (
        <PatientScreen
          patient={screen.patient}
          onDone={() => setScreen({ name: 'hub' })}
          onStage={(stage, meal) => setStage(screen.patient.patient_id, stage, meal)}
        />
      ) : (
        <HubScreen
          tab={tab}
          entries={entries}
          onTab={setTab}
          onNew={() => setScreen({ name: 'scan' })}
          onOpen={(e) => setScreen({ name: 'patient', patient: e.patient })}
        />
      )}
      <StatusBar style="light" />
    </>
  );
}
