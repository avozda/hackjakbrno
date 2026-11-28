import type { ReactNode } from 'react';
import { View } from 'react-native';

import type { IntakeMeal, LeftoverResult, Patient, Recipe } from '../api';
import { Page, TopBar } from '../layout';
import type { PatientData } from '../nurse/intake';
import { LeftoversReview } from '../nurse/LeftoversReview';
import { MacroCard } from '../nurse/MacroCard';
import { NurseTabs } from '../nurse/NurseApp';
import { PatientInfo } from '../nurse/PatientInfo';
import { PhotoPair } from '../nurse/ReviewScreen';
import { WardAnalyticsView } from '../nurse/WardAnalyticsScreen';
import { TrayCameraView } from '../TrayCameraModal';
import { PatientHomeView, PatientProfileView, PatientResultView } from '../patient/views';
import { IntroScreen } from '../IntroScreen';
import { RoleScreen } from '../RoleScreen';

// Sample data for the dev gallery: the real FNUSA diet-3 Monday lunch and a week of intake.
const patient: Patient = { patient_id: '6', code: 'c71a02b80e60ac9be215834f435f984e' };
const noop = () => undefined;

const at = (daysAgo: number, hour: number) => {
  const d = new Date();
  d.setDate(d.getDate() - daysAgo);
  d.setHours(hour, 5, 0, 0);
  return d.toISOString();
};
const meal = (daysAgo: number, hour: number, code: string, energy: number, protein: number, status = 'final'): IntakeMeal => ({
  at: at(daysAgo, hour), energy_percent: energy, protein_percent: protein, status, meal: code,
  before_document_reference_id: '10', after_document_reference_id: '12',
});
const meals: IntakeMeal[] = [
  meal(0, 12, 'Ob', 49, 43, 'preliminary'), meal(0, 7, 'Sn', 70, 66), meal(1, 18, 'Ve', 28, 31), meal(1, 12, 'Ob', 49, 40),
  meal(1, 7, 'Sn', 50, 52), meal(2, 18, 'Ve', 85, 80), meal(2, 12, 'Ob', 92, 88), meal(2, 7, 'Sn', 78, 75),
  meal(3, 18, 'Ve', 64, 58), meal(3, 12, 'Ob', 100, 100), meal(3, 7, 'Sn', 81, 77), meal(4, 18, 'Ve', 73, 70), meal(4, 12, 'Ob', 88, 91),
];
const today = new Date().toISOString().slice(0, 10);

const base: PatientData = { intake: null, openTray: null, error: null, loading: false, refreshing: false, reload: noop };
const full: PatientData = {
  ...base,
  intake: {
    days: [{ date: today, meals: 2, energy_kj: 2858, protein_g: 27.6, carbs_g: 84.2, fat_g: 24.5 }],
    recent_meals: meals.slice(0, 3),
    meals,
    low_intake: true,
    rule: '',
    diet: 3,
    daily_target: { date: today, diet: 3, energy_kj: 8800, energy_kcal: 2103, protein_g: 82, carbs_g: 255, fat_g: 75 },
  },
};
const recipes: Recipe[] = [
  { meal: 'Ob', name: '*vepřová pečeně selská N', energy_kj: 1633.4, protein_g: 27.99, carbs_g: 7.74, fat_g: 27.15 },
  { meal: 'Ob', name: '*brambory vařené N', energy_kj: 510, protein_g: 3.8, carbs_g: 26.2, fat_g: 0.2 },
  { meal: 'Ob', name: '*kapusta - N', energy_kj: 492.42, protein_g: 2.2, carbs_g: 7.06, fat_g: 9.25 },
  { meal: 'Ob', name: '*polévka drůbeží s drobením N + D', energy_kj: 271.57, protein_g: 4.66, carbs_g: 9.06, fat_g: 0.75 },
];
const waiting: PatientData = {
  ...full,
  openTray: {
    before_document_reference_id: '10',
    tray: {
      status: 'completed', task_id: '1', updated_at: null, error: null,
      result: { ok: true, needs_confirmation: false, tag: { diet: 3, meal: 'Ob', date: today, seconds: 2 }, recipes, totals: {}, fhir: { patient: '6', nutrition_order: null }, warnings: [] },
    },
  },
};
const item = (index: number, left: number, confidence: 'high' | 'medium' | 'low', amount: number, unit: 'g' | 'ml') => ({
  index, name: recipes[index - 1].name, meal: 'Ob', kind: 'loose' as const, fraction_left: left, confidence, note: '',
  portion: { amount, unit }, energy_kj: 0, protein_g: 0, carbs_g: 0, fat_g: 0,
});
const nutrients = { energy_kj: 0, energy_kcal: 0, protein_g: 0, carbs_g: 0, fat_g: 0 };
const estimate: LeftoverResult = {
  items: [item(1, 0.75, 'low', 90, 'g'), item(2, 0, 'high', 200, 'g'), item(3, 0.5, 'medium', 150, 'g'), item(4, 0, 'high', 200, 'ml')],
  intake: { eaten: nutrients, served: nutrients, percent_eaten: { energy: 49, protein: 43 } },
  needs_confirmation: true, warnings: [], model: 'sample',
};

const detailIntake = {
  eaten: { energy_kj: 1435, energy_kcal: 343, protein_g: 16.6, carbs_g: 40.7, fat_g: 12.4 },
  served: { energy_kj: 2907, energy_kcal: 695, protein_g: 38.7, carbs_g: 50.1, fat_g: 37.4 },
  percent_eaten: { energy: 49, protein: 43 },
};

const framed = (title: string, children: ReactNode) => (
  <View className="flex-1 bg-background">
    <TopBar onBack={noop} title={title} />
    <Page>{children}</Page>
  </View>
);

export const FIXTURES: { name: string; element: ReactNode }[] = [
  { name: '00a-intro', element: <IntroScreen onDone={noop} /> },
  { name: '00b-intro-last', element: <IntroScreen onDone={noop} initialStep={3} /> },
  { name: '01-role', element: <RoleScreen onChoose={noop} /> },
  { name: '02-nurse-prehled', element: <NurseTabs patient={patient} data={full} screen="overview" capturing={false} onScreen={noop} onNew={noop} onAfterPhoto={noop} onReview={noop} /> },
  { name: '03-nurse-prehled-empty', element: <NurseTabs patient={patient} data={{ ...base, intake: { days: [], recent_meals: [], meals: [], low_intake: false, rule: '' } }} screen="overview" capturing={false} onScreen={noop} onNew={noop} onAfterPhoto={noop} onReview={noop} /> },
  { name: '04-nurse-jidla', element: <NurseTabs patient={patient} data={waiting} screen="meals" capturing={false} onScreen={noop} onNew={noop} onAfterPhoto={noop} onReview={noop} /> },
  { name: '05-nurse-kontrola', element: framed('Kontrola · …984e', <LeftoversReview result={estimate} recipes={recipes} busy={false} onConfirm={noop} />) },
  { name: '05b-nurse-kontrola-edit', element: framed('Kontrola · …984e', <LeftoversReview result={estimate} recipes={recipes} busy={false} onConfirm={noop} initialOpen={2} />) },
  { name: '06-nurse-kontrola-saved', element: framed('Kontrola · …984e', <LeftoversReview result={{ ...estimate, confirmed: true }} recipes={recipes} busy={false} />) },
  { name: '06b-nurse-detail', element: framed('Oběd · so 28. 11.', <><LeftoversReview result={{ ...estimate, confirmed: true }} recipes={recipes} busy={false} hideTotals summary={<MacroCard intake={detailIntake} />} /></>) },
  // Example meal detail; the photos are placeholder dog pictures (Dog CEO API), not trays.
  { name: '06c-nurse-detail-photos', element: framed('Oběd · so 28. 11.', <><PhotoPair before="https://images.dog.ceo/breeds/tervuren/maverick.jpg" after="https://images.dog.ceo/breeds/otterhound/n02091635_2277.jpg" /><LeftoversReview result={{ ...estimate, confirmed: true }} recipes={recipes} busy={false} hideTotals summary={<MacroCard intake={detailIntake} />} /></>) },
  { name: '07-nurse-pacient', element: <PatientInfo patient={patient} onBack={noop} onScanAnother={noop} onSwitchRole={noop} /> },
  { name: '08-patient-home', element: <PatientHomeView patient={patient} waiting={null} meals={meals.slice(0, 5)} busy={null} error={null} onPhoto={noop} onProfile={noop} /> },
  { name: '08b-patient-home-empty', element: <PatientHomeView patient={patient} waiting={null} meals={[]} busy={null} error={null} onPhoto={noop} onProfile={noop} /> },
  { name: '09-patient-home-error', element: <PatientHomeView patient={patient} waiting={null} meals={meals.slice(0, 5)} busy={null} error={"Na fotce není čitelný štítek. Vyfoťte celý podnos i se štítkem."} onPhoto={noop} onProfile={noop} /> },
  { name: '10-patient-after', element: <PatientHomeView patient={patient} waiting={{ meal: 'Ob' }} meals={meals.slice(0, 5)} busy={null} error={null} onPhoto={noop} onProfile={noop} /> },
  { name: '10b-patient-profile', element: <PatientProfileView patient={patient} onBack={noop} onScanAnother={noop} onSwitchRole={noop} /> },
  { name: '11-patient-done', element: <PatientResultView status="sent" afterUri={null} onRetry={noop} onRetake={noop} onHome={noop} /> },
  { name: '11b-patient-failed', element: <PatientResultView status="failed" afterUri={null} message="Bez připojení. Zkuste to znovu." onRetry={noop} onRetake={noop} onHome={noop} /> },
  { name: '12-camera-before', element: <TrayCameraView request={{ title: 'Foto před jídlem' }} onDone={noop} /> },
  { name: '12b-camera-after', element: <TrayCameraView request={{ title: 'Foto po jídle', ghostUri: 'https://images.dog.ceo/breeds/retriever-golden/n02099601_3004.jpg' }} onDone={noop} /> },
  {
    name: '13-ward-analytics',
    element: (
      <WardAnalyticsView
        ward={{
          source: 'IRIS FHIR SQL Builder (IntakeSQL.*)',
          patients_tracked: 3,
          patients_flagged: 1,
          unconfirmed_total: 2,
          patients: [
            { patient_id: '6', code: '1a2279ba201639edf13d9cf9c0bd984e', meals: 5, avg_energy_percent: 42, low_meals: 3, last_meal_at: at(0, 12), low_intake_flag: true, unconfirmed_meals: 1 },
            { patient_id: '14', meals: 4, avg_energy_percent: 68, low_meals: 1, last_meal_at: at(0, 12), low_intake_flag: false, unconfirmed_meals: 1 },
            { patient_id: '22', meals: 3, avg_energy_percent: 88, low_meals: 0, last_meal_at: at(0, 7), low_intake_flag: false, unconfirmed_meals: 0 },
          ],
        }}
        dishes={[
          { dish: '*vepřová pečeně selská N', meals_observed: 8, avg_percent_left: 62.5, avg_percent_eaten: 37.5, served_protein_g: 28, served_energy_kj: 1633, category: 'maso' },
          { dish: '*kapusta - N', meals_observed: 8, avg_percent_left: 41.0, avg_percent_eaten: 59.0, served_protein_g: 2.2, served_energy_kj: 492, category: 'zelenina' },
        ]}
        alerts={[
          { id: 1, patient_id: '6', observation_id: '99', flag_id: '12', active: true, low_meals: 2, evaluated_meals: 3, latest_energy_percent: 38, rule: null, event_time_utc: at(0, 12) },
        ]}
        loading={false}
        refreshing={false}
        error={null}
        onRefresh={noop}
        onBack={noop}
        onSelectPatient={noop}
      />
    ),
  },
];
