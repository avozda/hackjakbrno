Include (Ensemble, HS.FHIRServer)

Class Stoptusin.IntakeAlertProcess Extends Ens.BusinessProcess
{

Property TargetConfigName As Ens.DataType.ConfigName [ InitialExpression = "FHIRRepoOperation" ];

Property AlertOperationName As Ens.DataType.ConfigName [ InitialExpression = "Stoptusin.AlertOperation" ];

Property LowIntakePercent As %Numeric [ InitialExpression = 50 ];

Property LowIntakeMeals As %Integer [ InitialExpression = 2 ];

Parameter SETTINGS = "TargetConfigName:Basic:selector?context={Ens.ContextSearch/ProductionItems?targets=1&productionName=@productionId},AlertOperationName:Basic:selector?context={Ens.ContextSearch/ProductionItems?targets=1&productionName=@productionId},LowIntakePercent:Basic,LowIntakeMeals:Basic";

Method OnRequest(pRequest As HS.FHIRServer.Interop.Request, Output pResponse As HS.FHIRServer.Interop.Response) As %Status
{
    Set tSC = ..SendRequestSync(..TargetConfigName, pRequest, .pResponse)
    If $$$ISERR(tSC) Return tSC

    Try {
        If '$IsObject(pRequest.Request) || '$IsObject(pResponse) || '$IsObject(pResponse.Response) Return tSC
        Set method = $ZCONVERT(pRequest.Request.RequestMethod, "U")
        If (method '= "POST") && (method '= "PUT") Return tSC

        Set path = $ZSTRIP(pRequest.Request.RequestPath, "<", "/")
        If ($Extract(path, 1, 11) '= "Observation") || (path [ "$validate") Return tSC

        Set statusCode = +pResponse.Response.Status
        If (statusCode '= 200) && (statusCode '= 201) Return tSC

        Set obs = ..ReadPayloadJson(pResponse.QuickStreamId, pResponse.Response.Json)
        If '$IsObject(obs) {
            Set obs = ..ReadPayloadJson(pRequest.QuickStreamId, "")
        }
        If '$IsObject(obs) Return tSC
        If '..IsMealIntakeObservation(obs) Return tSC

        Set patientId = ..ExtractPatientId(obs)
        If patientId = "" Return tSC

        Set obsId = obs.%Get("id")
        If obsId = "" Set obsId = pResponse.Response.Id

        Set baseUrl = pRequest.Request.BaseURL
        If baseUrl = "" Set baseUrl = "/fhir/r4"
        Set sessionApp = pRequest.Request.SessionApplication
        If sessionApp = "" Set sessionApp = "/fhir/r4"
        Do ..EvaluateAndSyncFlag(patientId, obsId, baseUrl, sessionApp, pRequest.Request.Username, pRequest.Request.Roles)
    } Catch ex {
        $$$LOGWARNING("IntakeAlertProcess post-hook failed: " _ ex.DisplayString())
    }
    Return tSC
}

Method ReadPayloadJson(pQuickStreamId As %String, pFallbackJson As %DynamicAbstractObject) As %DynamicObject [ Private ]
{
    If $IsObject(pFallbackJson) Return pFallbackJson
    If pQuickStreamId = "" Return ""
    Set qs = ##class(HS.SDA3.QuickStream).%OpenId(pQuickStreamId)
    If '$IsObject(qs) Return ""
    Do qs.Rewind()
    If qs.Size = 0 Return ""
    Try {
        Return {}.%FromJSON(qs)
    } Catch {
        Return ""
    }
}

Method IsMealIntakeObservation(pObs As %DynamicObject) As %Boolean [ Private ]
{
    If pObs.%Get("resourceType") '= "Observation" Return 0
    Set codeObj = pObs.%Get("code")
    If '$IsObject(codeObj) Return 0
    Set codings = codeObj.%Get("coding")
    If '$IsObject(codings) Return 0
    Set iter = codings.%GetIterator()
    While iter.%GetNext(.idx, .cd) {
        If $IsObject(cd) && (cd.%Get("system") = "urn:stoptusinapp:observation") && (cd.%Get("code") = "meal-intake") {
            Return 1
        }
    }
    Return 0
}

Method ExtractPatientId(pObs As %DynamicObject) As %String [ Private ]
{
    Set subj = pObs.%Get("subject")
    If '$IsObject(subj) Return ""
    Set ref = subj.%Get("reference")
    If ref = "" Return ""
    Return $Piece(ref, "/", $Length(ref, "/"))
}

Method ExtractEnergyPercent(pObs As %DynamicObject) As %String [ Private ]
{
    Set comps = pObs.%Get("component")
    If $IsObject(comps) {
        Set iter = comps.%GetIterator()
        While iter.%GetNext(.idx, .c) {
            If '$IsObject(c) Continue
            Set codeObj = c.%Get("code")
            If '$IsObject(codeObj) Continue
            Set codings = codeObj.%Get("coding")
            If '$IsObject(codings) Continue
            Set citer = codings.%GetIterator()
            While citer.%GetNext(.cidx, .cd) {
                If $IsObject(cd) && (cd.%Get("code") = "energy-percent-eaten") {
                    Set vq = c.%Get("valueQuantity")
                    If $IsObject(vq) && (vq.%Get("value") '= "") Return vq.%Get("value")
                }
            }
        }
    }
    Set vqTop = pObs.%Get("valueQuantity")
    If $IsObject(vqTop) && (vqTop.%Get("value") '= "") Return vqTop.%Get("value")
    Return ""
}

Method SendFhir(pBaseUrl As %String, pSessionApp As %String, pUsername As %String, pRoles As %String, pMethod As %String, pPath As %String, pQuery As %String = "", pBody As %DynamicObject = "") As %DynamicObject [ Private ]
{
    Set req = ##class(HS.FHIRServer.Interop.Request).%New()
    Set req.Request = ##class(HS.FHIRServer.API.Data.Request).%New()
    Set req.Request.BaseURL = pBaseUrl
    Set req.Request.SessionApplication = pSessionApp
    Set req.Request.Username = pUsername
    Set req.Request.Roles = pRoles
    Set req.Request.RequestMethod = pMethod
    Set req.Request.RequestPath = pPath
    Set req.Request.QueryString = pQuery
    Set req.Request.RequestFormatCode = $$$FHIRContentCodeJSON
    Set req.Request.ResponseFormatCode = $$$FHIRContentCodeJSON
    Set req.Request.Prefer = "return=representation"
    If $IsObject(pBody) {
        Set qs = ##class(HS.SDA3.QuickStream).%New()
        Do pBody.%ToJSON(qs)
        Do qs.Rewind()
        Set req.QuickStreamId = qs.%Id()
        Set req.Request.RequestFormatCode = $$$FHIRContentCodeJSON
    }
    Set tSC = ..SendRequestSync(..TargetConfigName, req, .resp)
    If $$$ISERR(tSC) || '$IsObject(resp) Return ""
    Return ..ReadPayloadJson(resp.QuickStreamId, resp.Response.Json)
}

Method EvaluateAndSyncFlag(pPatientId As %String, pObsId As %String, pBaseUrl As %String, pSessionApp As %String, pUsername As %String, pRoles As %String) As %Status [ Private ]
{
    Set bundle = ..SendFhir(pBaseUrl, pSessionApp, pUsername, pRoles, "GET", "Observation", "patient=Patient/" _ pPatientId _ "&code=urn:stoptusinapp:observation|meal-intake&_count=100")
    If '$IsObject(bundle) Return $$$OK
    Set entries = bundle.%Get("entry")
    If '$IsObject(entries) Return $$$OK

    // Sort non-cancelled Observations by effectiveDateTime (ascending key, walk backwards for newest 3)
    Kill sorted
    Set iter = entries.%GetIterator()
    While iter.%GetNext(.idx, .entry) {
        If '$IsObject(entry) Continue
        Set res = entry.%Get("resource")
        If '$IsObject(res) Continue
        If res.%Get("status") = "cancelled" Continue
        Set dt = res.%Get("effectiveDateTime")
        If dt = "" Set dt = "0000"
        Set rid = res.%Get("id")
        Set pct = ..ExtractEnergyPercent(res)
        If pct '= "" {
            Set sorted(dt _ "|" _ rid) = +pct
        }
    }

    Set lowCount = 0
    Set evalCount = 0
    Set latestPct = 0
    Set k = ""
    For {
        Set k = $Order(sorted(k), -1)
        Quit:k=""
        Set evalCount = (evalCount + 1)
        Set val = sorted(k)
        If evalCount = 1 Set latestPct = val
        If val <= ..LowIntakePercent Set lowCount = (lowCount + 1)
        Quit:evalCount>=3
    }

    Set isLow = (lowCount >= ..LowIntakeMeals)
    Set ruleText = ..LowIntakeMeals _ " of the last 3 meals at or below " _ ..LowIntakePercent _ "% of served energy"
    Set nowUtc = $ZDATETIME($ZTIMESTAMP, 3, 7)

    // Lookup existing canonical Flag for this patient
    Set flagBundle = ..SendFhir(pBaseUrl, pSessionApp, pUsername, pRoles, "GET", "Flag", "identifier=urn:stoptusinapp:low-intake-flag|" _ pPatientId)
    Set existing = ""
    If $IsObject(flagBundle) {
        Set fEntries = flagBundle.%Get("entry")
        If $IsObject(fEntries) && (fEntries.%Size() > 0) {
            Set first = fEntries.%Get(0)
            If $IsObject(first) Set existing = first.%Get("resource")
        }
    }

    Set existingStatus = ""
    Set existingId = ""
    Set periodStart = nowUtc
    If $IsObject(existing) {
        Set existingStatus = existing.%Get("status")
        Set existingId = existing.%Get("id")
        Set existingPeriod = existing.%Get("period")
        If $IsObject(existingPeriod) && (existingPeriod.%Get("start") '= "") {
            Set periodStart = existingPeriod.%Get("start")
        }
    }

    // Only write Flag when low intake is active, or when deactivating a previously active Flag
    If ('isLow) && ((existingId = "") || (existingStatus = "inactive")) Return $$$OK

    Set flag = {}
    Set flag.resourceType = "Flag"
    Set idArr = []
    Set idObj = {}
    Set idObj.system = "urn:stoptusinapp:low-intake-flag"
    Set idObj.value = pPatientId
    Do idArr.%Push(idObj)
    Set flag.identifier = idArr
    Set flag.status = $Select(isLow:"active", 1:"inactive")

    Set catArr = []
    Set catObj = {}
    Set catCoding = []
    Set catCd = {}
    Set catCd.system = "http://terminology.hl7.org/CodeSystem/flag-category"
    Set catCd.code = "clinical"
    Set catCd.display = "Clinical"
    Do catCoding.%Push(catCd)
    Set catObj.coding = catCoding
    Set catObj.text = "Clinical"
    Do catArr.%Push(catObj)
    Set flag.category = catArr

    Set codeObj = {}
    Set codeCoding = []
    Set codeCd = {}
    Set codeCd.system = "urn:stoptusinapp:flag"
    Set codeCd.code = "low-meal-intake"
    Set codeCd.display = "Low meal intake"
    Do codeCoding.%Push(codeCd)
    Set codeObj.coding = codeCoding
    Set codeObj.text = ruleText
    Set flag.code = codeObj

    Set subjObj = {}
    Set subjObj.reference = "Patient/" _ pPatientId
    Set flag.subject = subjObj

    Set periodObj = {}
    Set periodObj.start = periodStart
    If 'isLow Set periodObj.end = nowUtc
    Set flag.period = periodObj

    If existingId '= "" {
        Set flag.id = existingId
        Set savedFlag = ..SendFhir(pBaseUrl, pSessionApp, pUsername, pRoles, "PUT", "Flag/" _ existingId, "", flag)
    } Else {
        Set savedFlag = ..SendFhir(pBaseUrl, pSessionApp, pUsername, pRoles, "POST", "Flag", "", flag)
    }
    Set flagId = existingId
    If $IsObject(savedFlag) && (savedFlag.%Get("id") '= "") Set flagId = savedFlag.%Get("id")

    // Emit structured alert event into AlertOperation (recorded in Stoptusin.AlertLog + Message Trace)
    Set alert = ##class(Stoptusin.LowIntakeAlert).%New()
    Set alert.PatientId = pPatientId
    Set alert.ObservationId = pObsId
    Set alert.FlagId = flagId
    Set alert.Active = isLow
    Set alert.LowMeals = lowCount
    Set alert.EvaluatedMeals = evalCount
    Set alert.LatestEnergyPercent = latestPct
    Set alert.RuleText = ruleText
    Set alert.EventTimeUTC = nowUtc
    Do ..SendRequestAsync(..AlertOperationName, alert, 0)
    Return $$$OK
}

}
