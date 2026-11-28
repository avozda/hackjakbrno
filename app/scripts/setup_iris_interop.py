"""Install, compile, and activate the IRIS Interoperability intake-alert Production.

Wires the FHIR R4 endpoint (/fhir/r4) through FHIRSERVERPKG.FoundationProduction:
    /fhir/r4 -> InteropService (HS.FHIRServer.Interop.Service)
             -> Stoptusin.IntakeAlertProcess (Ens.BusinessProcess)
                  |--sync--> FHIRRepoOperation (HS.FHIRServer.Interop.Operation)
                  `--async-> Stoptusin.AlertOperation -> Stoptusin.AlertLog (SQL)

Safe to run repeatedly (idempotent). Works over the IRIS superserver port from Python,
so it runs both locally (`make iris-interop`) and in Railway pre-deploy (`bootstrap_iris.py`).
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

import iris

from app import config
from app.tray.fhir_store import LOW_INTAKE_MEALS, LOW_INTAKE_PERCENT

SRC_DIR = config.ROOT / "app" / "scripts" / "iris_src" / "Stoptusin"
CLASS_FILES = [
    ("Stoptusin.LowIntakeAlert", SRC_DIR / "LowIntakeAlert.cls"),
    ("Stoptusin.AlertLog", SRC_DIR / "AlertLog.cls"),
    ("Stoptusin.AlertOperation", SRC_DIR / "AlertOperation.cls"),
    ("Stoptusin.IntakeAlertProcess", SRC_DIR / "IntakeAlertProcess.cls"),
]

PRODUCTION_NAME = "FHIRSERVERPKG.FoundationProduction"
# Every /fhir/r4 request passes through the production; with one worker a photo upload would hold up
# all other requests.
FHIR_WORKERS = 4
PRODUCTION_XML = f"""<Production Name="FHIRSERVERPKG.FoundationProduction" TestingEnabled="true" LogGeneralTraceEvents="false">
  <Description>Stoptusin hospital nutrition FHIR R4 intake-alert production</Description>
  <ActorPoolSize>2</ActorPoolSize>
  <Item Name="InteropService" Category="FHIR" ClassName="HS.FHIRServer.Interop.Service" PoolSize="0" Enabled="true" Foreground="false" Comment="Receives /fhir/r4 requests from HS.FHIRServer.RestHandler" LogTraceEvents="false" Schedule="">
    <Setting Target="Host" Name="TargetConfigName">Stoptusin.IntakeAlertProcess</Setting>
  </Item>
  <Item Name="Stoptusin.IntakeAlertProcess" Category="Nutrition" ClassName="Stoptusin.IntakeAlertProcess" PoolSize="{FHIR_WORKERS}" Enabled="true" Foreground="false" Comment="Forwards FHIR requests and evaluates 2-of-3 low-intake alerts on meal-intake Observations" LogTraceEvents="false" Schedule="">
    <Setting Target="Host" Name="TargetConfigName">FHIRRepoOperation</Setting>
    <Setting Target="Host" Name="AlertOperationName">Stoptusin.AlertOperation</Setting>
    <Setting Target="Host" Name="LowIntakePercent">{LOW_INTAKE_PERCENT}</Setting>
    <Setting Target="Host" Name="LowIntakeMeals">{LOW_INTAKE_MEALS}</Setting>
  </Item>
  <Item Name="FHIRRepoOperation" Category="FHIR" ClassName="HS.FHIRServer.Interop.Operation" PoolSize="{FHIR_WORKERS}" Enabled="true" Foreground="false" Comment="Local IRIS FHIR R4 repository" LogTraceEvents="false" Schedule="">
  </Item>
  <Item Name="Stoptusin.AlertOperation" Category="Nutrition" ClassName="Stoptusin.AlertOperation" PoolSize="1" Enabled="true" Foreground="false" Comment="Persists clinical low-intake alerts to Stoptusin.AlertLog" LogTraceEvents="false" Schedule="">
  </Item>
</Production>
"""

INSTALLER_CLS = """Class Stoptusin.InteropSetup Extends %RegisteredObject
{

ClassMethod ImportClassFromStream(pSource As %String) As %Status
{
    Set stream = ##class(%Stream.TmpCharacter).%New()
    Do stream.Write(pSource)
    Do stream.Rewind()
    Return $SYSTEM.OBJ.LoadStream(stream, "ck/display=none")
}

ClassMethod ConfigureProduction(pProdName As %String, pXml As %String, pAppKey As %String) As %Status
{
    Set tSC = $$$OK
    Try {
        // Update ProductionDefinition XData cleanly
        Set xdata = ##class(%Dictionary.XDataDefinition).%OpenId(pProdName _ "||ProductionDefinition")
        If '$IsObject(xdata) {
            Set xdata = ##class(%Dictionary.XDataDefinition).%New()
            Set xdata.Name = "ProductionDefinition"
            Do xdata.parentSetObjectId(pProdName)
        }
        Do xdata.Data.Clear()
        Do xdata.Data.Write(pXml)
        Set tSC = xdata.%Save()
        If $$$ISERR(tSC) Return tSC

        Set tSC = $SYSTEM.OBJ.Compile(pProdName, "ck/display=none")
        If $$$ISERR(tSC) Return tSC

        // Start or update the active production, and configure auto-start on IRIS reboot
        Set active = ##class(Ens.Director).GetActiveProductionName()
        Set running = ##class(Ens.Director).IsProductionRunning()
        If running && (active = pProdName) {
            Set tSC = ##class(Ens.Director).UpdateProduction(15, 1)
        } Else {
            If running && (active '= "") {
                Do ##class(Ens.Director).StopProduction(15, 1)
            }
            Set tSC = ##class(Ens.Director).StartProduction(pProdName)
        }
        If $$$ISERR(tSC) Return tSC
        Do ##class(Ens.Director).SetAutoStart(pProdName)

        // Route the FHIR endpoint through InteropService
        Set cspConfig = ##class(HS.Util.RESTCSPConfig).URLIndexOpen(pAppKey)
        If '$IsObject(cspConfig) {
            Return $$$ERROR($$$GeneralError, "HS.Util.RESTCSPConfig not found for " _ pAppKey)
        }
        If cspConfig.ServiceConfigName '= "InteropService" {
            Set cspConfig.ServiceConfigName = "InteropService"
            Set tSC = cspConfig.%Save()
            If $$$ISERR(tSC) Return tSC
        }
    } Catch ex {
        Set tSC = ex.AsStatus()
    }
    Return tSC
}

}
"""


def _fhir_app_key() -> str:
    return "/" + urlparse(config.FHIR_BASE_URL).path.strip("/")


def _check_status(ip, sc, label: str) -> None:
    if not ip.classMethodBoolean("%SYSTEM.Status", "IsOK", sc):
        msg = ip.classMethodString("%SYSTEM.Status", "GetErrorText", sc)
        raise RuntimeError(f"IRIS {label} failed: {msg}")


def _load_cls(ip, cls_name: str, source: str) -> None:
    # Write source into a %Stream.GlobalCharacter via native API and compile with $SYSTEM.OBJ.LoadStream
    stream = ip.classMethodObject("%Stream.GlobalCharacter", "%New")
    chunk = 16000
    for i in range(0, len(source), chunk):
        stream.invokeVoid("Write", source[i : i + chunk])
    stream.invokeVoid("Rewind")
    sc = ip.classMethodValue("%SYSTEM.OBJ", "LoadStream", stream, "ck/display=none")
    _check_status(ip, sc, f"LoadStream({cls_name})")


def ensure_interop_production() -> None:
    """Install Stoptusin.* classes, configure & start FoundationProduction, and wire /fhir/r4."""
    conn = iris.createConnection(
        config.IRIS_HOST, config.IRIS_PORT, config.FHIR_NAMESPACE,
        config.IRIS_USERNAME, config.IRIS_PASSWORD,
    )
    try:
        ip = iris.createIRIS(conn)
        _load_cls(ip, "Stoptusin.InteropSetup", INSTALLER_CLS)
        for cls_name, path in CLASS_FILES:
            _load_cls(ip, cls_name, path.read_text(encoding="utf-8"))
        app_key = _fhir_app_key()
        sc = ip.classMethodValue(
            "Stoptusin.InteropSetup", "ConfigureProduction",
            PRODUCTION_NAME, PRODUCTION_XML, app_key,
        )
        _check_status(ip, sc, "ConfigureProduction")
        print(f"IRIS Interoperability Production {PRODUCTION_NAME} active on {app_key}", flush=True)
    finally:
        conn.close()


def main() -> None:
    ensure_interop_production()


if __name__ == "__main__":
    main()
