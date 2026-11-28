Class Stoptusin.AlertOperation Extends Ens.BusinessOperation
{

Parameter INVOCATION = "Queue";

Method OnLowIntakeAlert(pRequest As Stoptusin.LowIntakeAlert, Output pResponse As Ens.Response) As %Status
{
    Set tSC = $$$OK
    Try {
        Set entry = ##class(Stoptusin.AlertLog).%New()
        Set entry.PatientId = pRequest.PatientId
        Set entry.ObservationId = pRequest.ObservationId
        Set entry.FlagId = pRequest.FlagId
        Set entry.Active = pRequest.Active
        Set entry.LowMeals = pRequest.LowMeals
        Set entry.EvaluatedMeals = pRequest.EvaluatedMeals
        Set entry.LatestEnergyPercent = pRequest.LatestEnergyPercent
        Set entry.RuleText = pRequest.RuleText
        Set entry.EventTimeUTC = pRequest.EventTimeUTC
        Set tSC = entry.%Save()
        If $$$ISERR(tSC) Return tSC

        If pRequest.Active {
            $$$LOGALERT("LOW INTAKE ALERT Patient/" _ pRequest.PatientId _ " Flag/" _ pRequest.FlagId _ " (" _ pRequest.LowMeals _ " of last " _ pRequest.EvaluatedMeals _ " meals low; rule: " _ pRequest.RuleText _ "; latest " _ pRequest.LatestEnergyPercent _ "%)")
        } Else {
            $$$LOGINFO("LOW INTAKE CLEARED Patient/" _ pRequest.PatientId _ " Flag/" _ pRequest.FlagId _ " (" _ pRequest.LowMeals _ " of last " _ pRequest.EvaluatedMeals _ " meals low; rule: " _ pRequest.RuleText _ ")")
        }
    } Catch ex {
        Set tSC = ex.AsStatus()
    }
    Return tSC
}

XData MessageMap
{
<MapItems>
  <MapItem MessageType="Stoptusin.LowIntakeAlert">
    <Method>OnLowIntakeAlert</Method>
  </MapItem>
</MapItems>
}

}
