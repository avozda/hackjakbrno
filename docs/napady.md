# Nápady nad rámec zadání

Stav: 28. 11. 2026. Výzva „Kolik toho pacient snědl“, tým Stoptusin.

Dokument sbírá rozšíření, která se zadáním souvisejí, ale nejsou v něm napsaná. Slouží k rozhodnutí, co stihnout do odevzdání a co zmínit jen v pitchi jako další směr. Technický návrh modelu je v [model.md](model.md).

## Výchozí teze

Známé pilotní projekty (Bern, Padova, Korea) příjem jen měří. Zadání chce totéž a navíc alert. Krok, který nikdo nepopsal, je **uzavřít smyčku: z měření rovnou vytvořit návrh zásahu**.

## Přehled

Dopad a pracnost jsou odhad týmu, ne změřená hodnota.

| # | Nápad | Dopad na porotu | Pracnost | Data k dispozici | Ověřeno |
|---|---|---|---|---|---|
| 1 | Návrh náhrady místo alertu | vysoký | střední | ano, receptury | mechanismus ano, šíře výběru ne |
| 2 | Sacharidy pro diabetiky (dieta 9) | vysoký | nízká | ano, dieta 9 je ve fotkách | regulatorní rámec ne |
| 3 | Nutriční dluh jako jedno číslo | střední | nízká | ano, po zavedení denních cílů | ne |
| 4 | Tác jako senzor stavu pacienta | vysoký | vysoká | ne, chybí delší pobyty | ne, hypotéza |
| 5 | Úhrada: doložená malnutrice v DRG | střední | žádná (jen pitch) | netýká se | ne |
| 6 | První český dataset nemocničních jídel s váhou | střední | nízká | vzniká provozem | licenční a etická stránka ne |

**Doporučené pořadí:** 1 jako hlavní příběh, 2 jako nejlevnější přídavek, 3 jako zobrazení. Body 4 až 6 jen do pitche.

## 1. Návrh náhrady místo alertu

**Problém.** Alert „pacient jí málo“ přidává sestře a nutričnímu terapeutovi práci, ale neříká, co udělat.

**Mechanismus.**
- Systém sleduje, kterou složku pacient opakovaně nechává (například třikrát po sobě maso).
- Z receptur téže diety vybere jídlo se srovnatelnými bílkovinami a energií, které pacient podle historie jí.
- Nutričnímu terapeutovi se zobrazí návrh ke schválení. Systém sám nic neobjednává.

**Co je potřeba.**
- Historie snědených podílů po složkách na pacienta (výstup modelu, ve FHIR jako `Observation`).
- Vyhledání podobných receptur: vector search nad recepturami v IRIS. Embeddingy názvů a složení receptur neobsahují data pacientů, takže mohou jít přes `app/llm.py`.
- Návrh jako FHIR `NutritionOrder` se stavem `intent = proposal`.

**Ukázka na hackathonu.** Simulovaný pacient se třemi obědy, u všech zůstane maso. Aplikace zobrazí deficit bílkovin a dvě náhrady z jídelníčku 23. až 29. 11.

**Vazba na cenu InterSystems.** Používá FHIR server, vector search i agenta nad IRIS for Health.

**Rizika.**
- Jídelníček v podkladech pokrývá jen diety 3, 4 a 9 na jeden týden. Výběr náhrad bude úzký.
- Náhrada musí respektovat dietní omezení. V prototypu to zajišťuje jen filtr na stejnou dietu.

## 2. Sacharidy pro diabetiky (dieta 9)

**Problém.** Inzulin k jídlu se dávkuje na celou porci. Když pacient sní polovinu, hrozí hypoglykemie.

**Mechanismus.** Stejná pipeline jako pro bílkoviny, jen se z receptur bere sloupec sacharidů. Výstup: „snědl 22 g z 60 g sacharidů“.

**Co je potřeba.** Nic nového v modelu. Sacharidy jsou v `nutricni-hodnoty-receptury.csv`, dieta 9 je mezi 14 fotkami.

**Ukázka na hackathonu.** Tác diety 9 před a po, vedle sebe plánované a snědené sacharidy.

**Rizika.**
- Aplikace nesmí doporučovat dávku inzulinu. Doporučení dávky by z ní dělalo zdravotnický prostředek vyšší třídy. Zobrazuje se jen snědené množství.
- Podnosy diety 9 nesou dvě jídla najednou (snídaně s přesnídávkou, večeře s druhou večeří). Je potřeba určit, ke kterému jídlu se sacharidy počítají.

## 3. Nutriční dluh jako jedno číslo

**Problém.** Pět záznamů „snědl polovinu“ lékaři neřekne, jak vážná situace je.

**Mechanismus.** Kumulovaný rozdíl mezi cílem a skutečným příjmem bílkovin a energie za pobyt, vedený jako křivka podobně jako teplota. Příklad: „za 5 dní chybí 210 g bílkovin“.

**Co je potřeba.**
- Denní cíl na pacienta. V prototypu plánovaná hodnota diety z `nutricni-hodnoty-souhrny-doplnene.csv`, v provozu cíl od nutričního terapeuta.
- Součet přes talíř, sipping a sondovou nebo parenterální výživu (rozšíření ze zadání).

**Ukázka na hackathonu.** Graf dluhu na obrazovce pacienta v mobilní aplikaci.

**Rizika.** Plán kuchyně není individuální potřeba pacienta. Bez cíle od terapeuta je číslo jen orientační.

## 4. Tác jako senzor stavu pacienta

**Problém.** Zhoršení stavu (infekce, delirium, deprese) se často pozná pozdě.

**Mechanismus.**
- Náhlý propad příjmu nebo změna vzorce se vyhodnotí jako signál ke kontrole.
- Vzorec podle typu složky: pacient nechává jen tuhé složky → podnět k posouzení kousání a polykání a k mechanicky upravené dietě.

**Co je potřeba.** Data z delších pobytů a klinické výsledky ke zpětnému ověření. Ty nemáme.

**Ukázka na hackathonu.** Jen simulace na vymyšlených datech, v pitchi označená jako další směr.

**Rizika.** Jde o hypotézu, ne o prokázaný prediktor. Bez validace hrozí falešné poplachy.

## 5. Úhrada: doložená malnutrice v DRG

**Problém.** Nástroj potřebuje ekonomické zdůvodnění, jinak zůstane pilotem.

**Mechanismus.** Malnutrice doložená měřeným příjmem se dá vykázat jako vedlejší diagnóza. To může zvýšit úhradu hospitalizačního případu.

**Co je potřeba.** Ověřit v metodice CZ-DRG, zda a o kolik malnutrice jako vedlejší diagnóza mění zařazení případu. **Dokud to není doložené, v pitchi to nezazní jako fakt.**

**Rizika.** Tvrzení je neověřené. Platí pro některé zahraniční systémy DRG, pro český to není potvrzené.

## 6. První český dataset nemocničních jídel s váhou

**Problém.** Česká nemocniční strava ve veřejných datasetech chybí. Model se učí na italské menze (FLIC).

**Mechanismus.** Každá oprava od sestry a každé kontrolní vážení se ukládá jako označený pár před/po. Dataset roste provozem bez práce navíc.

**Co je potřeba.**
- Ukládat opravy ve stejném formátu jako `data/fnusa/vahy.csv`.
- Souhlas FNUSA se zveřejněním a posouzení etickou komisí. Fotky nesmí obsahovat štítek ani nic, co vede k pacientovi.

**Přínos.** Pro zadavatele podklad k publikaci, pro další nemocnice hotový základ.

**Rizika.** Opravy od sester jsou odhad, ne váha. Do datasetu patří odděleně od vážených párů.

## Silné stránky v rámci zadání

Pro úplnost body, kterými lze vyniknout i bez rozšíření:

1. **Bílkoviny po složkách** místo „půlky talíře“, změřené proti váze a porovnané s odhadem po čtvrtinách.
2. **Přiznaná nejistota:** u polévky a bílého jídla na bílém talíři se aplikace zeptá sestry jedním ťuknutím.
3. **Nezdržuje:** sken kódu a dvě fotky, vyhodnocení běží na pozadí.
4. **Fotky neopustí nemocnici,** inference běží na CPU bez GPU.
5. **Bez šablony tácu:** normalizace přes okraj nádoby funguje s jiným nádobím i v jiné nemocnici.
6. **Zápis do FHIR** na IRIS for Health.

## Otevřené body

- Přesnost modelu je změřená jen na FLIC s ručními maskami (MAE 6,3 %). Na tácech FNUSA zatím není změřeno nic.
- Fotky nesmí jít přes `app/llm.py` (Gemini). Přes něj smí jen texty bez vazby na pacienta.
- Bod 5 čeká na ověření v metodice CZ-DRG.
- Bod 2 čeká na rozhodnutí, jak počítat dvojitá jídla diety 9.
