# Sběr vážených párů před/po (cca 3 min na tác)

1. Tác před výdejem: telefon shora, celý tác v záběru i se štítkem, bez blesku. Uložit jako `<id>_pred.jpg`. `id` = `<datum>_<jidlo>_<dieta>_<poradi>`, např. `2026-11-28_Ob_3_01`.
2. Zvážit každou složku zvlášť (talíř/miska s jídlem minus tára prázdné nádoby; tára jednou pro každý typ nádoby). Balené kusy vážit v obalu, obal zvážit zvlášť.
3. Po jídle tentýž tác, stejný úhel a vzdálenost, nic nepřerovnávat: `<id>_po.jpg`. Zvážit zbytek každé složky stejně jako v bodě 2.
4. Do `vahy.csv` jeden řádek na složku: `id,datum,jidlo,dieta,receptura,gramy_pred,gramy_po`. `receptura` přesně podle jídelníčku (např. `*brambory vařené N`), `dieta` podle sloupce jídelníčku (štítek 2 = dieta 4).
5. Snězenou složku zapsat `gramy_po = 0`. Nesnědenou, ale odnesenou (ovoce do kapsy) poznamenat do sloupce navíc, nezapisovat jako 0.
6. Cíl: ≥ 15 tácu z různých dnů a jídel (test pipeline), ideálně i několik s velkým zbytkem.
7. Kalibrace polévkové misky (jednou, 5 min): složka `data/fnusa/kalibrace_misky/`. Tutéž misku FNUSA vyfotit shora při známé náplni (polévka nebo obarvená voda), aspoň 4 úrovně včetně plné, ideálně 1,0 / 0,75 / 0,5 / 0,25 / 0,1 hmotnosti plné náplně (odebírat lžící, vážit), 2 fotky na úroveň. Do `kalibrace.csv` řádek na fotku: `foto,podil` (např. `miska_050_a.jpg,0.5`).
