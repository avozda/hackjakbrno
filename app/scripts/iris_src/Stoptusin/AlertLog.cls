Class Stoptusin.AlertLog Extends %Persistent
{

Property PatientId As %String(MAXLEN = 100);

Property ObservationId As %String(MAXLEN = 100);

Property FlagId As %String(MAXLEN = 100);

Property Active As %Boolean;

Property LowMeals As %Integer;

Property EvaluatedMeals As %Integer;

Property LatestEnergyPercent As %Double;

Property RuleText As %String(MAXLEN = 300);

Property EventTimeUTC As %String(MAXLEN = 40);

Index PatientIdx On PatientId;

}
