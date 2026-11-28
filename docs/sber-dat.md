# Oběd FNUSA – vážené páry na jednu obrazovku (cca 3 min na podnos)

**Potřeba:** digitální váha s rozlišením 1 g, telefon, fixa a papírky, lžíce, ubrousky, notebook s repem.

**Pořadí na každém podnosu** (papírek s pořadím `01`, `02`, … položit ke štítku):
1. **Foto PŘED:** víčka sundat, telefon kolmo shora, celý podnos i se štítkem v záběru, bez blesku. Vždy stejné místo, světlo a výška (telefon opřít o krabici nebo stojan, cca 50 cm nad podnosem).
2. **Vážit PŘED:** každou nádobu s jídlem zvlášť (brutto), číslo napsat na papírek k nádobě. Balené kusy v obalu.
3. **Jíst** podle plánu níže. Snědený podíl stačí odhadnout lžící, přesné číslo dá váha. Plán hlídá jen rozložení.
4. **Foto PO:** stejné místo, výška a světlo. Nic nepřerovnávat, nádoby nechat na podnosu tam, kde byly.
5. **Vážit PO:** každou nádobu se zbytkem (brutto). Pak ji vysypat, otřít a zvážit prázdnou: to je **tára přesně té nádoby**.
6. **Zapsat** do `data/fnusa/vahy.csv` řádek na složku, gramy **čisté**: `gramy_pred = brutto před − tára`, `gramy_po = brutto po − tára`. Snězeno celé = `0`.

**Soubory:** `id = <datum>_<jidlo>_<dieta>_<poradi>`, tedy `2026-11-28_Ob_3_01_pred.jpg` a `2026-11-28_Ob_3_01_po.jpg`. Dieta podle štítku (štítek 2 = zapsat 4). `receptura` podle jídelníčku (`nutricni-hodnoty-receptury-doplnene.csv`, datum 2026-11-28, jídlo `Ob`). Stačí jednoznačný začátek názvu (`*rizoto`, `*polévka celerová`). Název s čárkou musí být v uvozovkách.
```
id,datum,jidlo,dieta,receptura,gramy_pred,gramy_po
2026-11-28_Ob_3_01,2026-11-28,Ob,3,*polévka celerová krémová N + D,310,305
2026-11-28_Ob_3_01,2026-11-28,Ob,3,"*rizoto s masem,zeleninou a sýrem d.3,9,BLP",402,196
2026-11-28_Ob_3_01,2026-11-28,Ob,3,salát okurkový - N,98,0
```

**Smíšené složky:**
- **Rizoto** (s masem, zeleninou a sýrem) je jedna receptura, tedy **jedna složka a jeden řádek**. Maso ani sýr nevybírat a nevážit zvlášť. Jíst lžící průřezem, ne vyzobat maso: kJ a bílkoviny se počítají z podílu hmotnosti a s vyzobaným masem by neplatily. Takový podnos poznamenat do sloupce `poznamka`.
- **Frikasé a špecle na jednom talíři** (dieta 4): před jídlem je rozdělit nejde, proto obě složky zapsat **jedním řádkem** `*krůtí frikasé se zeleninou D & *těstoviny špecle` s gramy celého talíře. Porovná se součet obou. Když je kuchyň dá na dva talíře, vážit zvlášť jako obvykle.
- **Nouzově, jen když není čas vážit složky** (porota váží po složkách, tohle je poslední možnost): jeden řádek na podnos s `receptura = PODNOS` a gramy celého jídla bez nádob. Porovná se jen součet a korekce se z toho nepočítá.

**Rizoto a polévka rozhodují** (u diety 3 je rizoto 76 % kJ a 86 % bílkovin porce, 1 % chyby podílu ≈ 35 kJ):
- **Rizoto:** po jídle zbytek nechat jako hromádku, jak ho nechá pacient. Nerozhrnovat ho po talíři a nestírat ke kraji, protože odhad vychází z plochy a tvaru hromady. Jíst průřezem (viz výše).
- **Polévka:** jíst lžící z misky, misku nenaklánět a zbytek nepřelévat. Odhad vychází z hladiny, proto fotit kolmo shora tak, aby byla vidět celá hladina i okraj misky, bez odlesku světla. Kapky na okraji před fotkou neotírat.
- **Salát:** nálev zůstává i po snědení, takže zbytek nálevu nechat v misce a zvážit s ním.

**Kolik párů:** stihne se **3–4 podnosy**. Každý pár musí co nejvíc rozšířit rozsah, proto mít snědené podíly co nejrozdílnější a pokrýt rizoto i polévku od „nic“ po „vše“. Diety 3 a 9 (rizoto) mají přednost, dieta 4 jen jako 4. podnos. Plán (snědeno):

| podnos | polévka | rizoto | salát |
|---|---|---|---|
| 01 (d3) | čtvrt | tři čtvrtě | vše |
| 02 (d9) | tři čtvrtě | čtvrt | nic |
| 03 (d3) | vše | půl | půl |
| 04 (d9 nebo d4) | nic | vše (d4: frikasé + špecle půl) | čtvrt |

Korekce zkreslení podle formy potřebuje aspoň 5 vážených složek jedné formy, takže se z 3–4 párů **jen spočítá a ukáže, neaplikuje se**. Report u každé formy ukáže informativní fit `váha ≈ a + b·odhad`. Při větším sběru: 10 a víc podnosů, každá úroveň snědeného (nic / čtvrt / půl / tři čtvrtě / vše) aspoň dvakrát na složku.

**Vyhodnocení** (notebook, složka `hackjakbrno/`):
```
.venv/Scripts/python.exe -m training.check_sber
.venv/Scripts/python.exe -m training.eval_fnusa
```
`check_sber` najde chybějící fotky, prohozené sloupce a překlepy v recepturách. U zkrácených názvů, řádků s `&` a `PODNOS` hlásí UPOZORNĚNÍ. To je v pořádku, `eval_fnusa` je spáruje (a co nespáruje, vypíše). CHYBY opravit. `eval_fnusa` vypíše a uloží `runs/eval_fnusa_<čas>.md`: odhad proti váze po složkách (v % porce i v g), snědené kJ a bílkoviny, MAE, chybu kJ na podnos, pokrytí intervalu, srovnání s konstantním odhadem a korekci (spočítanou, neaplikovanou). Lokální pipeline potřebuje na tomto CPU cca 25–35 s na pár. Další spuštění počítá jen nové páry.

Víc odhadců na stejných párech vedle sebe: `--odhadce pipeline,food_r1` (Food-R1 jen když běží lokální endpoint, jinak ho skript vynechá s hláškou). Hostovaný model (`--odhadce hosted --povolit-hosted`) **posílá fotky ven**, takže ho spouští jen uživatel sám se svým klíčem.

**Jak změřit Gemini** (jen uživatel, svým klíčem): v `.env` musí být `GOOGLE_API_KEY` a případně `LEFTOVER_MODEL`. Ve složce `hackjakbrno/` spusť nejdřív bez `--povolit-hosted`. Skript jen vypíše plán (páry × varianty × `LEFTOVER_SAMPLES` = počet volání a model) a nic nepošle. Pak tentýž příkaz s přepínačem:
```powershell
.venv\Scripts\python.exe -m training.eval_fnusa --data data/fnusa_generovane --hosted-varianty v1,v2,v2+check,v2+crops --max-paru 4 --povolit-hosted
```
4 páry × 4 varianty = 16 volání. To se vejde do bezplatného limitu Gemini (asi 20 dotazů na model a den). `--max-paru` vybere páry tak, aby pokryly polévku, hromadu, balené a kusy. Report dá vedle sebe pipeline a každou variantu (`v1` = dnešní zadání, `v2` = nové zadání s kontextem jídla, `+check` = měření lokální pipeline jen jako kontrola (pustí i pipeline na CPU), `+crops` = výřezy nádob): pořadí, pásma, rozhodnutí ≤ 50 %, pravidla a průměrný čas na pár. Výsledky zůstávají v cache, takže opakované spuštění nic znovu nevolá. Na syntetice (MAE po formách) stačí vyměnit `--data data/fnusa_syntetika`, na vážených párech z oběda `--data data/fnusa`.

---

# Obecný postup sběru

1. Tác před výdejem: telefon shora, celý tác v záběru i se štítkem, bez blesku. Uložit jako `<id>_pred.jpg`. `id` = `<datum>_<jidlo>_<dieta>_<poradi>`, např. `2026-11-28_Ob_3_01`.
2. Zvážit každou složku zvlášť (talíř/miska s jídlem minus tára prázdné nádoby; tára jednou pro každý typ nádoby). Balené kusy vážit v obalu, obal zvážit zvlášť.
3. Po jídle tentýž tác, stejný úhel a vzdálenost, nic nepřerovnávat: `<id>_po.jpg`. Zvážit zbytek každé složky stejně jako v bodě 2.
4. Do `vahy.csv` jeden řádek na složku: `id,datum,jidlo,dieta,receptura,gramy_pred,gramy_po`. `receptura` přesně podle jídelníčku (např. `*brambory vařené N`), `dieta` podle sloupce jídelníčku (štítek 2 = dieta 4).
5. Snězenou složku zapsat `gramy_po = 0`. Nesnědenou, ale odnesenou (ovoce do kapsy) poznamenat do sloupce navíc, nezapisovat jako 0.
6. Cíl: ≥ 15 tácu z různých dnů a jídel (test pipeline), ideálně i několik s velkým zbytkem.
7. Kalibrace polévkové misky (jednou, 5 min): složka `data/fnusa/kalibrace_misky/`. Tutéž misku FNUSA vyfotit shora při známé náplni (polévka nebo obarvená voda), aspoň 4 úrovně včetně plné, ideálně 1,0 / 0,75 / 0,5 / 0,25 / 0,1 hmotnosti plné náplně (odebírat lžící, vážit), 2 fotky na úroveň. Do `kalibrace.csv` řádek na fotku: `foto,podil` (např. `miska_050_a.jpg,0.5`).
