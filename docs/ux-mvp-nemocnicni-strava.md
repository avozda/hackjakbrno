# První návrh: záznam snědeného jídla na oddělení

Stav: návrh k ověření se sestrami FNUSA, 27. 11. 2026. Cílem je pořídit dvojici fotek konkrétního podnosu a zapsat **snědené množství po složkách**, energii a bílkoviny. Osoba, která s podnosem právě pracuje, má zvládnout každou fotku v jednom krátkém průchodu aplikací.

## Jedna úloha, dva okamžiky

```text
Výdej jídla:   naskenovat kód → vyfotit celý podnos → uložit „před“
Návrat jídla:  naskenovat stejný kód → vyfotit zbytky → zkontrolovat odhad → potvrdit
```

Kód musí označovat **jedno vydání jídla jednomu pacientovi**, ne jen dietu nebo název pokrmu. V pilotu může jít o unikátní kód podnosu; nemocnice musí určit, kde vznikne vazba kódu na pacienta a jak personál ověří správný podnos. Samotný sken není klinické ověření identity pacienta: [WHO doporučuje kontrolu alespoň dvěma identifikátory před poskytnutím péče](https://www.who.int/docs/default-source/patient-safety/patient-safety-solutions/ps-solution2-patient-identification.pdf). Postup pro výdej stravy musí potvrdit FNUSA. Pokud se použije náramek, aplikace předá identifikátor pouze serveru a dál pracuje s krátkodobým neprůhledným ID záznamu.

Předfoto může pořídit také kuchyně. Musí ale zachycovat **skutečně vydaný podnos**: dodané fotky FNUSA ukazují rozdíly mezi jídelníčkem a tím, co je na talíři. Fotografii vzorového menu proto nelze automaticky považovat za fotku konkrétní porce.

## Náčrt mobilního rozhraní

```text
┌─────────────────────────────────────┐
│ Kolik pacient snědl                 │
│                                     │
│        [ NASKENOVAT PODNOS ]        │
│                                     │
│ Čeká na foto po jídle               │
│ Oběd · podnos …4821 · 12:14         │
└─────────────────────────────────────┘
              ↓ sken téhož kódu
┌─────────────────────────────────────┐
│ Podnos …4821 · oběd · dieta 3       │
│ Foto po jídle                       │
│ [ obrys celého podnosu v hledáčku ] │
│                                     │
│         [ VYFOTIT ZBYTKY ]          │
│ Po focení: [ Znovu ] [ Použít ]     │
└─────────────────────────────────────┘
              ↓ odhad serveru
┌─────────────────────────────────────┐
│ Zkontrolovat snědené množství       │
│ Vepřové       25 % ·  7 g bílkovin │
│               [ Upravit ]          │
│ Brambory     100 % ·  4 g bílkovin │
│ Kapusta       50 % ·  1 g bílkovin │
│ Polévka      100 % ·  5 g bílkovin │
│                                     │
│ Celkem: 343 kcal · 17 g bílkovin   │
│        [ POTVRDIT ZÁZNAM ]          │
└─────────────────────────────────────┘
```

Čísla v náčrtu jsou **ilustrační**, nikoli výsledek měření. Upravovat lze každou složku samostatně; rychlá ruční volba pro pilot je „nic / polovina / vše“, další volby „čtvrt / tři čtvrtiny / nelze určit“ jsou pod tlačítkem „Upravit“. [Pětibodová škála 0–100 %](https://pmc.ncbi.nlm.nih.gov/articles/PMC6770921/) se v nemocničním výzkumu používá; místní použitelnost ověří pilot. Změna okamžitě přepočítá součet ze známé nemocniční receptury. Pokud receptura nebo složka chybí, ukáže se „živiny nelze spočítat“, nikoli 0 kcal. Nízká jistota odhadu se zobrazí u konkrétní složky a vyžádá kontrolu.

Po potvrzení se obrazovka vrátí na skener. Přehled čekajících podnosů je sekundární; personál nemusí hledat pacienta v seznamu. Všechny texty jsou česky, hlavní akce mají velkou dotykovou plochu a stav je vyjádřen textem i barvou. Bez povinných gest. Hledáček vede k záběru celého jídla bez pacienta a osobních údajů na štítku. Údaje o pacientovi, diagnóza a rodné číslo se v mobilním rozhraní nezobrazují. [NHS doporučuje testovat celý postup s reálnými uživateli včetně práce mimo aplikaci](https://service-manual.nhs.uk/standards-and-technology/service-standard-points/4-make-the-service-simple-to-use).

## Co se stane při odchylce

| Situace | Reakce rozhraní |
| --- | --- |
| Neznámý kód nebo kód jiného jídla | Zastavit přiřazení fotky; nabídnout nový sken a kontakt na odpovědnou osobu. |
| Chybí fotka „před“ | Umožnit záznam pouze s ručním odhadem a jasně jej označit; neskrývat chybějící referenci. |
| Rozmazaná fotka nebo část podnosu mimo záběr | Ještě před odesláním nabídnout opakování; po odeslání ponechat možnost nahradit snímek. |
| Na podnosu je jiné jídlo než v receptuře | Vyžádat opravu složek nebo označení „jiné jídlo“; z neznámé složky neodvozovat živiny. |
| Síť či výpočet selže | Zachovat rozpracovanou úlohu a nabídnout opakování; ruční záznam jako zálohu. Ukládání fotek offline na zařízení předem ověřit s nemocniční IT a pravidly ochrany dat. |
| Nejistý modelový výsledek | Zvýraznit dotčenou složku a vyžádat potvrzení/opravu. Žádné automatické klinické upozornění z nepotvrzeného odhadu. |

## Navržené rozhraní React Native → FastAPI → IRIS

Současná Expo aplikace na mainu umí pořídit a zmenšit fotku, pak ji **přímo** ukládá do FHIR `Binary` a `DocumentReference`. To je funkční technický základ. Cílový tok pro nemocniční pilot vede požadavky přes FastAPI: mobilní balíček nebude obsahovat přihlašovací údaje k IRIS ani rozhodovat o pacientské vazbě.

| Operace FastAPI (návrh) | Vstup a odpověď |
| --- | --- |
| `POST /v1/meal-captures/resolve` | Skenovaný kód → neprůhledné `capture_id`, typ jídla, dieta, očekávaná fáze (`before`/`after`); bez jména pacienta. |
| `POST /v1/meal-captures/{id}/photos` | Multipart JPEG + fáze + klíč proti duplicitě → potvrzení uložení. Server ověří pořadí a uloží fotku do nemocniční infrastruktury. |
| `GET /v1/meal-captures/{id}/estimate` | Stav výpočtu, seznam složek, snědený podíl, kcal, bílkoviny a jistota. Neznámé hodnoty jsou `null`, ne nula. |
| `POST /v1/meal-captures/{id}/review` | Potvrzené či opravené podíly po složkách → přepočtený výsledek a audit změny. |

Server páruje fotky podle `capture_id`, načítá recepturu a gramáž, odděluje odhad modelu od potvrzeného výsledku a vede záznam o ruční úpravě. Přístup k pacientské identitě a nemocničním systémům patří serveru. FHIR uložení fotek může navázat na již ověřený mechanismus `Binary` + `DocumentReference`; [NutritionOrder je objednávka stravy](https://hl7.org/fhir/R4/nutritionorder.html), zatímco pro potvrzený příjem je třeba s FNUSA navrhnout vhodné mapování, například [profilované Observation](https://hl7.org/fhir/R4/observation.html). Autentizace personálu, šifrované spojení a audit přístupu jsou podmínky pilotu v nemocniční síti.

## První realizovatelný řez

1. **Použitelnost:** vyzkoušet s personálem 5–8 skutečných průchodů „před“ a „po“ v podmínkách oddělení. Změřit čas, počet omylů ve skenu/párování a zda jde úlohu dokončit při přerušení práce. Číslo 5–8 je návrh pilotu, ne statisticky dostatečný vzorek pro klinické závěry.
2. **Funkční prototyp:** unikátní kód podnosu, dvě fotky, přehled očekávaných složek z receptury, ruční procenta a výpočet kcal/bílkovin. To vytvoří použitelnou referenci ještě před nasazením modelu.
3. **Model jako návrh k potvrzení:** vyhodnotit odhad na skutečných párech FNUSA se zváženými zbytky po složkách. Automatická čísla ukázat až s chybou a možností opravy; syntetické fotografie slouží k vývoji, ne jako měření přesnosti na oddělení.
4. **Upozornění na nízký příjem:** až z potvrzených jídel a podle prahu schváleného klinickým týmem; odděleně od samotného focení. [ESPEN doporučuje](https://www.espen.org/files/ESPEN-Guidelines/ESPEN_guideline_on_hospital_nutrition.pdf) u nutričně rizikových pacientů sledovat příjem denně a při příjmu ≤ 50 % **energetické potřeby po tři dny** zahájit nutriční intervenci. Nejde o 50 % jediného podnosu.

### Ověřit s FNUSA před implementací pilotu

- Kdo fyzicky fotí při výdeji a při návratu, kde může být unikátní kód a zda lze podnos spárovat už v kuchyni?
- Které údaje smí pracovník vidět při kontrole správného jídla a jak probíhá ověření pacienta v současném postupu?
- Jak vypadá výpadek Wi-Fi, sdílení telefonu a přihlášení personálu na oddělení?
- Kdo potvrzuje nejistý odhad a kdo má dostat upozornění na nízký příjem?

## Podklady

- [Zadání a současný stav projektu](../README.md); [rešerše datasetů a existujících modelů](dataset-resources.md).
- Podklady kuchyně FNUSA: `CTI-ME.txt`, `fotky-parovani.csv` a opravené receptury ve vývojovém datasetu. Obsahují jen snímky plných podnosů; skutečné fotky vrácených jídel zatím chybí.
