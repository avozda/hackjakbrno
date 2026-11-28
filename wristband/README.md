# wristband

Stand-in for a patient's hospital wristband. A static page that shows a QR code with a random
128-bit hex code; every refresh makes a new one. Scanning it in stoptusinapp creates (or finds)
a FHIR `Patient` with that code as its identifier (`urn:stoptusinapp:wristband|<code>`).

Run `make wristband` from the repo root and open http://localhost:8090.

Several patients at once: http://localhost:8090/?n=3 (or `?n=5`, up to 10). These codes stay in the
browser across refreshes until **Nové kódy**; the last 4 characters (highlighted) are how the app
names the patient (`Pacient …984e`). The page prints one card per wristband.

`vendor/qrcode-generator-1.4.4.js` is [qrcode-generator](https://github.com/kazuhikoarase/qrcode-generator) (MIT).
