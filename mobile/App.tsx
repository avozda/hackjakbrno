import { StatusBar } from 'expo-status-bar';
import { useState } from 'react';

import type { Patient } from './src/fhir';
import { PatientScreen } from './src/PatientScreen';
import { ScanScreen } from './src/ScanScreen';

// Flow: scan wristband QR -> patient profile -> tray photo(s) for that patient.
export default function App() {
  const [patient, setPatient] = useState<Patient | null>(null);

  return (
    <>
      {patient ? (
        <PatientScreen patient={patient} onDone={() => setPatient(null)} />
      ) : (
        <ScanScreen onPatient={setPatient} />
      )}
      <StatusBar style={patient ? 'dark' : 'light'} />
    </>
  );
}
