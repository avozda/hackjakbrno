# Aktuální pravidla flow: porce.

Tento dokument nahrazuje původní zjednodušený flow návrh. Referenční UI je [Portrait Blackbar demo](portrait-blackbar/index.html).

## Pracovní plocha

- Výchozí obrazovkou jsou **Aktivní podnosy**: jeden řádek na každý současně rozpracovaný výdej.
- Záznam nese vlastní ID výdeje, pacienta nebo lůžko, typ jídla, dietu, čas a stav.
- Stavy: čeká na fotku před → čeká na foto po → ke kontrole → odesílání / čeká na odeslání → potvrzeno.
- Potvrzený záznam se přesune do **Dokončených** až po potvrzení serverem. Při chybě zůstává v Aktivních a lze jej odeslat znovu.

## Založení výdeje

1. Zvolit jednu ze dvou cest: naskenovat QR přinesený pro pilot, nebo vybrat připraveného testovacího pacienta či konkrétní lůžko ze seznamu.
2. Ověřit přiřazené jídlo a dietu. Sestra údaje ze štítku ručně nepřepisuje.
3. Aplikace založí samostatné ID výdeje a otevře pořízení fotky před jídlem.
4. Po pořízení snímku se podnos vrátí do Aktivních; lze rovnou založit další výdej.

QR je cesta pro pilot, nikoli předpoklad, že současný kuchyňský štítek QR obsahuje. QR identifikuje připravený testovací záznam; aplikace před focením ukáže přiřazené údaje. Náhradní cesta přes seznam zůstává dostupná.

## Návrat a kontrola

1. Vrácený podnos otevřít z Aktivních podle pacienta/lůžka, jídla, diety a času.
2. Pořídit fotku zbytků na stejném podnose; jídlo se nepřesypává.
3. Zobrazit vedle sebe fotku před a po a odhad snědeného množství po složkách.
4. Sestra může odhad upravit, zkontroluje přijatou energii a bílkoviny a zvolí **Potvrdit a odeslat**.
5. Po potvrzení serveru přesunout výdej do Dokončených. Při výpadku zachovat data i stav v Aktivních a nabídnout opakování odeslání.

## Fotografie a identifikace

- Fotografovat celý podnos shora, bez osoby a bez zbytečných osobních údajů v záběru.
- Fotky před a po patří k témuž ID výdeje.
- Číslo oddělení nebo „lůžková část“ ze štítku samo o sobě nemusí určovat konkrétní lůžko.
- Jde o demonstrační UI: kamera a QR mohou být použity v prohlížeči s oprávněním; výpočty, data a serverové potvrzení jsou v prototypu simulované.
