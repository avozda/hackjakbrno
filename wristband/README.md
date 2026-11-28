# wristband

Stand-in for a patient's hospital wristband. A static page that shows a QR code with a random
128-bit hex code; every refresh makes a new one. Scanning it in the porce. app creates (or finds)
a FHIR `Patient` with that code as its identifier (`urn:stoptusinapp:wristband|<code>`).

Run `make wristband` from the repo root and open http://localhost:8090.

`vendor/qrcode-generator-1.4.4.js` is [qrcode-generator](https://github.com/kazuhikoarase/qrcode-generator) (MIT).
