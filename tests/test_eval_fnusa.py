"""training/eval_fnusa.py: metriky, korekce a vstupy na malých ručních datech, bez modelů."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from training import eval_fnusa as ev
from training.eval_fnusa import Polozka


def P(id_: str, forma: str, vaha: float, odhad: float | None, kj: float = 1000.0, b: float = 10.0, g: float = 200.0) -> Polozka:
    return Polozka(id_, f"r_{id_}_{forma}", forma, vaha, odhad, g, kj, b)


@dataclass(frozen=True)
class Comp:
    recipe: str
    form: str
    energy_kj: float
    protein_g: float
    gramy_norma: float = 0.0


# ---------------------------------------------------------------- metriky


def test_metriky_rucne() -> None:
    pol = [P("a", "sypke", 0.5, 0.4, kj=1000, b=20, g=200), P("a", "tekute", 1.0, 0.8, kj=500, b=5, g=300),
           P("b", "sypke", 0.0, 0.1, kj=1000, b=20, g=200)]
    m = ev.metriky(pol, [p.zbylo_odhad for p in pol])
    assert m["mae_pb"] == pytest.approx((10 + 20 + 10) / 3)
    assert m["mae_g"] == pytest.approx((20 + 60 + 20) / 3)
    # podnos a: (0,5−0,4)·1000 + (1−0,8)·500 = 200 kJ; podnos b: (0−0,1)·1000 = −100
    assert m["mae_kj_podnos"] == pytest.approx(150)
    assert m["bias_kj_podnos"] == pytest.approx(50)
    assert m["mae_b_podnos"] == pytest.approx(((0.1 * 20 + 0.2 * 5) + 2) / 2)
    assert m["mae_kj_podnos_rel"] == pytest.approx((200 / 1500 + 100 / 1000) / 2 * 100)
    assert m["podnosu"] == 2 and m["neurceno"] == 0


def test_metriky_neurceno_jde_do_podnosu_nahradou() -> None:
    pol = [P("a", "sypke", 0.5, None, kj=1000), P("a", "kase", 0.0, 0.0, kj=100)]
    m = ev.metriky(pol, [p.zbylo_odhad for p in pol], nahrada=[0.2, 0.2])
    assert m["neurceno"] == 1
    assert m["mae_pb"] == pytest.approx(0.0)  # jen určená složka
    assert m["mae_kj_podnos"] == pytest.approx(300)  # (0,5 − 0,2) · 1000


def test_konstanta_loo_vynechava_vlastni_podnos() -> None:
    pol = [P("a", "x", 1.0, 0), P("a", "x", 0.0, 0), P("b", "x", 0.2, 0), P("c", "x", 0.4, 0)]
    k = ev.konstanta_loo(pol)
    assert k[0] == pytest.approx(0.3) and k[1] == pytest.approx(0.3)
    assert k[2] == pytest.approx((1.0 + 0.0 + 0.4) / 3)
    assert k[3] == pytest.approx((1.0 + 0.0 + 0.2) / 3)


# ---------------------------------------------------------------- korekce


def test_pav_je_neklesajici_a_prumeruje_poruseni() -> None:
    xs, ys = ev._pav([0.0, 0.1, 0.2, 0.3], [0.0, 0.4, 0.2, 1.0])
    assert all(b >= a for a, b in zip(ys, ys[1:]))
    f = ev.fit_izotonicka([0.0, 0.1, 0.2, 0.3], [0.0, 0.4, 0.2, 1.0])
    assert f(0.15) == pytest.approx(0.3)  # 0,4 a 0,2 se slijí do 0,3
    assert f(-1) == 0.0 and f(5) == 1.0


def test_linearni_fit_a_orez() -> None:
    f = ev.fit_linearni([0.0, 0.5, 1.0], [0.1, 0.35, 0.6])
    assert f(0.2) == pytest.approx(0.2)
    assert ev.fit_linearni([0.0, 1.0], [0.0, 2.0])(1.0) == 1.0  # ořez do 0..1


def test_korekce_pod_min_n_se_nepouzije() -> None:
    pol = [P(f"t{i}", "tekute", 0.5, 0.9) for i in range(4)]
    kor, souhrn = ev.korekce_loo(pol, min_n=5)
    assert kor == [p.zbylo_odhad for p in pol]
    assert souhrn[0].zvoleno == "zadna" and souhrn[0].n == 4


def test_korekce_opravi_systematicke_zkresleni() -> None:
    # polévka: pipeline hlásí zbylo = 0,5 + 0,5·pravda (hladina klesá pomaleji než objem)
    pravda = [0.0, 0.1, 0.25, 0.4, 0.5, 0.6, 0.75, 0.9, 1.0]
    pol = [P(f"t{i}", "tekute", v, 0.5 + 0.5 * v) for i, v in enumerate(pravda)]
    kor, souhrn = ev.korekce_loo(pol, min_n=5)
    k = souhrn[0]
    assert k.zvoleno in {"linearni", "izotonicka"}
    assert k.mae[k.zvoleno] < k.mae_bez
    assert ev.metriky(pol, kor)["mae_pb"] < ev.metriky(pol, [p.zbylo_odhad for p in pol])["mae_pb"]
    assert len(k.uzly) == 21 and k.uzly[-1][1] == pytest.approx(1.0, abs=0.01)


def test_korekce_bez_zkresleni_nic_nemeni() -> None:
    pravda = [0.0, 0.2, 0.4, 0.6, 0.8, 1.0]
    pol = [P(f"t{i}", "sypke", v, v) for i, v in enumerate(pravda)]  # odhad přesný
    kor, souhrn = ev.korekce_loo(pol, min_n=5)
    assert souhrn[0].zvoleno == "zadna"
    assert kor == [p.zbylo_odhad for p in pol]


def test_korekce_je_po_formach_zvlast() -> None:
    pol = [P(f"t{i}", "tekute", v, 0.5 + 0.5 * v) for i, v in enumerate([0, 0.2, 0.4, 0.6, 0.8, 1.0])]
    pol += [P(f"t{i}", "platek", 0.3, 0.3) for i in range(3)]
    kor, souhrn = ev.korekce_loo(pol, min_n=5)
    s = {k.forma: k for k in souhrn}
    assert s["platek"].zvoleno == "zadna" and s["tekute"].zvoleno != "zadna"
    assert kor[-3:] == [0.3, 0.3, 0.3]


# ---------------------------------------------------------------- vstupy


HLAV = "id,datum,jidlo,dieta,receptura,gramy_pred,gramy_po\n"


def test_nacti_vahy_chyby_bez_padu(tmp_path: Path) -> None:
    h: list[str] = []
    assert ev.nacti_vahy(tmp_path / "vahy.csv", h) == {}
    assert "neexistuje" in h[0]

    (tmp_path / "vahy.csv").write_text("id;datum;jidlo;dieta;receptura;gramy_pred;gramy_po\n", encoding="utf-8")
    h = []
    assert ev.nacti_vahy(tmp_path / "vahy.csv", h) == {}
    assert "středník" in h[0]

    (tmp_path / "vahy.csv").write_text(HLAV + "a,2026-11-28,Ob,3,*rizoto,350,\"87,5\"\n"
                                       "a,2026-11-28,Ob,3,*salát,abc,10\n"
                                       "b,2026-11-28,Ob,3,*rizoto,300,320\n,,,,,,\n", encoding="utf-8")
    h = []
    d = ev.nacti_vahy(tmp_path / "vahy.csv", h)
    assert d["a"][0].gramy_po == 87.5 and d["a"][0].zbylo == pytest.approx(0.25)
    assert len(d["a"]) == 1 and any("PŘESKOČENO" in x and "gramy_pred" in x for x in h)
    assert d["b"][0].zbylo == 1.0 and any("zbylo víc" in x for x in h)


def test_nacti_vahy_syntetika_vyradi_simulovano_0(tmp_path: Path) -> None:
    (tmp_path / "vahy.csv").write_text(
        "id,datum,jidlo,dieta,receptura,gramy_pred,gramy_po,synteticke,simulovano\n"
        "s,2026-11-23,Ob,3,*máslo,100,100,1,0\ns,2026-11-23,Ob,3,*rýže,100,40,1,1\n", encoding="utf-8")
    h: list[str] = []
    d = ev.nacti_vahy(tmp_path / "vahy.csv", h)
    assert [r.receptura for r in d["s"]] == ["*rýže"] and d["s"][0].synteticke


def R(rec: str, gp: float, go: float) -> ev.Radek:
    return ev.Radek("a", "2026-11-28", "Ob", "3", rec, gp, go)


def test_sparuj_slozky_podle_nazvu() -> None:
    comps = [Comp("*polévka celerová N", "tekute", 856, 6.4), Comp("*rizoto s masem", "sypke", 3492, 43.1)]
    h: list[str] = []
    pol, podnos = ev.sparuj("a", [R("*rizoto s masem", 350, 175), R("*neznámé", 100, 0)], comps,
                            [0.9, 0.4], ["soup", "lgbm"], ["ok", "ok"], h)
    assert podnos is None
    assert (pol[0].forma, pol[0].zbylo_vaha, pol[0].zbylo_odhad, pol[0].kj) == ("sypke", 0.5, 0.4, 3492)
    assert pol[1].zbylo_odhad is None and any("není v kontextu" in x for x in h)


def test_sparuj_zacatek_nazvu_a_skupina() -> None:
    comps = [Comp("*polévka celerová krémová N + D", "tekute", 856, 6.4),
             Comp("*krůtí frikasé se zeleninou D", "platek", 1439, 35.6, gramy_norma=150),
             Comp("*těstoviny špecle", "sypke", 727, 7.6, gramy_norma=50)]
    h: list[str] = []
    pol, _ = ev.sparuj("a", [R("*polévka celerová", 300, 150), R("*krůtí frikasé se zeleninou D & *těstoviny špecle", 400, 100)],
                       comps, [0.5, 0.2, 0.6], ["", "", ""], ["", "", ""], h)
    assert h == []
    assert pol[0].receptura == "*polévka celerová krémová N + D" and pol[0].zbylo_odhad == 0.5
    sk = pol[1]
    assert sk.forma == "skupina" and sk.zbylo_vaha == 0.25
    assert sk.zbylo_odhad == pytest.approx((0.2 * 150 + 0.6 * 50) / 200)
    assert (sk.kj, sk.bilkoviny_g) == (pytest.approx(2166), pytest.approx(43.2))
    # nejednoznačný začátek názvu se nepáruje
    pol2, _ = ev.sparuj("a", [R("*t", 100, 0)], [Comp("*těstoviny", "sypke", 1, 1), Comp("*tvaroh", "kase", 1, 1)],
                        [0.1, 0.2], ["", ""], ["", ""], h)
    assert pol2[0].zbylo_odhad is None


@dataclass(frozen=True)
class Meal:
    receptura: str
    kj: float
    bilkoviny_g: float
    gramy_norma: float | None


def test_sparuj_obohaceni_z_meal_context_ma_prednost() -> None:
    comps = [Comp("*frikasé", "platek", 1000, 30), Comp("*špecle", "sypke", 700, 7)]
    extra = {"frikasé": Meal("*frikasé", 1439, 35.6, 300), "špecle": Meal("*špecle", 727, 7.6, 100)}
    pol, _ = ev.sparuj("a", [R("*frikasé & *špecle", 400, 100)], comps, [0.0, 1.0], ["", ""], ["", ""], [], extra)
    assert pol[0].zbylo_odhad == pytest.approx(0.25)  # váhy 300 : 100 z gramy_norma
    assert pol[0].kj == pytest.approx(2166) and pol[0].bilkoviny_g == pytest.approx(43.2)


def test_sparuj_rezim_podnos_porovnava_soucet() -> None:
    comps = [Comp("*polévka", "tekute", 800, 6, gramy_norma=300), Comp("*rizoto", "sypke", 3200, 40, gramy_norma=100)]
    pol, t = ev.sparuj("a", [R("PODNOS", 400, 200)], comps, [0.5, 0.5], ["", ""], ["", ""], [])
    assert pol == [] and t is not None
    assert t.zbylo_odhad == pytest.approx(0.5) and t.kj_snedeno_odhad == pytest.approx(2000)
    assert t.pokryti == 1.0
    _, t2 = ev.sparuj("a", [R("podnos", 400, 200)], comps, [1.0, None], ["", ""], ["", ""], [])
    assert t2 is not None and t2.zbylo_odhad == 1.0 and t2.pokryti == pytest.approx(0.75)


def test_main_chybejici_vstupy_hlasi_a_nepada(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert ev.main(["--data", str(tmp_path / "neni")]) == 1
    assert "neexistuje" in capsys.readouterr().out
    (tmp_path / "vahy.csv").write_text(HLAV, encoding="utf-8")
    assert ev.main(["--data", str(tmp_path), "--vystup", str(tmp_path / "runs")]) == 1
    assert "žádné použitelné řádky" in capsys.readouterr().out


def test_main_par_bez_fotek_je_hlaska(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "vahy.csv").write_text(HLAV + "x,2026-11-28,Ob,3,*rizoto,300,100\n", encoding="utf-8")
    assert ev.main(["--data", str(tmp_path), "--vystup", str(tmp_path / "runs")]) == 1
    out = capsys.readouterr().out
    assert "chybí fotka PŘED a PO" in out
    assert list((tmp_path / "runs").glob("eval_fnusa_*.md"))


# ---------------------------------------------------------------- odhadci vedle sebe


def test_hosted_bez_povoleni_se_nespusti(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    volano: list[str] = []
    monkeypatch.setitem(ev.ODHADCI, "hosted", lambda *a: volano.append("x") or [])
    (tmp_path / "vahy.csv").write_text(HLAV + "x,2026-11-28,Ob,3,*rizoto,300,100\n", encoding="utf-8")
    assert ev.main(["--data", str(tmp_path), "--odhadce", "hosted"]) == 1
    assert "--povolit-hosted" in capsys.readouterr().out and volano == []
    assert ev.main(["--data", str(tmp_path), "--odhadce", "neexistuje"]) == 1


def test_interval_ze_spolecneho_schematu() -> None:
    lo, hi = ev.interval(ev._schema("r", 0.5, "ok", "vision"))  # ok = medium = ±0,2 (intake.DEFAULT_HALF_WIDTH)
    assert (lo, hi) == (pytest.approx(0.3), pytest.approx(0.7))
    assert ev.interval(ev._schema("r", None, "unknown", "x")) == (None, None)
    pol = [P("a", "x", 0.5, 0.4), P("b", "x", 0.9, 0.4)]
    pol[0].lo, pol[0].hi, pol[1].lo, pol[1].hi = 0.2, 0.6, 0.2, 0.6
    assert ev.pokryti_intervalu(pol) == (50.0, pytest.approx(40.0), 2)


def test_dva_odhadci_vedle_sebe_v_reportu(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    comps = [Comp("*polévka celerová", "tekute", 856, 6.4), Comp("*rizoto s masem", "sypke", 3492, 43.1)]
    monkeypatch.setattr(ev, "kontext_jidla", lambda *a: comps)
    monkeypatch.setattr(ev, "obohaceni", lambda *a: {})
    monkeypatch.setitem(ev.ODHADCI, "pipeline", lambda pr, po, cs: [ev._schema(ev.recept(c), 0.5, "ok", "vision") for c in cs])
    monkeypatch.setitem(ev.ODHADCI, "food_r1", lambda pr, po, cs: [ev._schema(ev.recept(c), None, "unknown", "food_r1") for c in cs])
    monkeypatch.setattr(ev, "food_r1_dostupny", lambda: "")
    radky = []
    for i, (zp, zr) in enumerate([(300, 100), (150, 400), (0, 0)]):
        idx = f"2026-11-28_Ob_3_0{i}"
        (tmp_path / f"{idx}_pred.jpg").write_bytes(b"p" + bytes([i]))
        (tmp_path / f"{idx}_po.jpg").write_bytes(b"o" + bytes([i]))
        radky += [f"{idx},2026-11-28,Ob,3,*polévka celerová,300,{zp}", f"{idx},2026-11-28,Ob,3,*rizoto,400,{zr}"]
    (tmp_path / "vahy.csv").write_text(HLAV + "\n".join(radky) + "\n", encoding="utf-8")
    out_dir = tmp_path / "runs"
    assert ev.main(["--data", str(tmp_path), "--odhadce", "pipeline,food_r1", "--vystup", str(out_dir)]) == 0
    md = next(out_dir.glob("eval_fnusa_*.md")).read_text(encoding="utf-8")
    assert "| pipeline | 37,5 | 133,3 |" in md  # polévka 50+0+50, rizoto 25+50+50 p. b. → 37,5; g 150+0+150+100+200+200
    assert "NEAPLIKOVÁNO" in md and "food_r1 zbylo" in md and "neurčeno" in md
    csv_text = next(out_dir.glob("eval_fnusa_*.csv")).read_text(encoding="utf-8")
    assert csv_text.count("food_r1") == 6 and csv_text.count("\npipeline,") == 6
    # druhý běh jde z cache
    capsys.readouterr()
    assert ev.main(["--data", str(tmp_path), "--odhadce", "pipeline", "--vystup", str(out_dir)]) == 0
    assert "(cache)" in capsys.readouterr().out


# ---------------------------------------------------------------- společné schéma, intake, gramy


def test_odhadce_muze_vratit_gemini_radek_i_leftoverestimate() -> None:
    from app.vision.intake import LeftoverEstimate
    a = ev.jako_odhad({"name": "*rizoto", "fraction_left": 0.4, "confidence": "high"})
    assert isinstance(a, LeftoverEstimate) and (a.recipe, a.fraction_left, a.confidence) == ("*rizoto", 0.4, "high")
    b = ev._schema("*polévka", 0.5, "nizka", "vision")
    assert isinstance(b, LeftoverEstimate) and b.confidence == "low" and ev.jako_odhad(b) is b
    assert ev.jako_odhad(b.to_dict()) == b  # cache = to_dict / from_dict beze ztráty
    assert ev.jako_odhad({"recipe": "r", "fraction_left": 1.02, "confidence": "ok"}).fraction_left == 1.0


def test_snedeno_jde_pres_intake(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ev.snedeno(3492, 43.1, 0.25) == (pytest.approx(2619), pytest.approx(32.325))
    volano: list[int] = []
    puvodni = ev.intake.eaten
    monkeypatch.setattr(ev.intake, "eaten", lambda c, l: volano.append(1) or puvodni(c, l))
    ev.metriky([P("a", "x", 0.5, 0.4)], [0.4])
    assert volano  # metriky nepočítají kJ samy


def test_gramy_vazena_porce_a_norma() -> None:
    p = P("a", "sypke", 0.5, 0.25, g=400)  # zváženo 400 g, snědeno 200 g
    p.gramy_norma = 300
    m = ev.metriky([p], [0.25])
    assert m["mae_g"] == pytest.approx(100)  # (1 − 0,25) × 400 = 300 vs. 200
    assert m["mae_g_norma"] == pytest.approx(25)  # (1 − 0,25) × 300 = 225 vs. 200
    q = P("b", "sypke", 0.5, 0.25)
    assert ev.metriky([q], [0.25])["mae_g_norma"] != ev.metriky([q], [0.25])["mae_g_norma"]  # bez normy NaN


def test_sparuj_bere_gramy_normy_z_kontextu() -> None:
    comps = [Comp("*rizoto s masem", "sypke", 3492, 43.1)]
    extra = {"rizoto s masem": Meal("*rizoto s masem", 3492, 43.1, 417)}
    pol, _ = ev.sparuj("a", [R("*rizoto", 400, 100)], comps, [0.3], [""], ["ok"], [], extra)
    assert pol[0].gramy_norma == 417
    pol2, _ = ev.sparuj("a", [R("*rizoto", 400, 100)], comps, [0.3], [""], ["ok"], [])
    assert pol2[0].gramy_norma is None  # hrubý odhad podle formy se jako norma nevydává


def test_intake_podnosu_interval_a_neurceno() -> None:
    a = P("t", "x", 0.5, 0.5, kj=1000, b=10)
    a.lo, a.hi, a.jistota = 0.3, 0.7, "medium"
    n = P("t", "y", 0.0, None, kj=500, b=5)
    n.receptura = "jiná"
    [((kj_v, b_v), e)] = ev.intake_podnosu([a, n])
    assert kj_v == pytest.approx(500 + 500) and b_v == pytest.approx(10)
    assert e.kj.point == pytest.approx(500)  # neurčená = nesnězeno (konvence intake)
    assert (e.kj.lo, e.kj.hi) == (pytest.approx(300), pytest.approx(700 + 500))


# ---------------------------------------------------------------- co odhadce viděl při tréninku


def test_info_treninku_manifest_a_datum(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import os
    w = tmp_path / "amount_x.txt"
    w.write_text("model", encoding="utf-8")
    syn = tmp_path / "vahy.csv"
    syn.write_text("x", encoding="utf-8")
    monkeypatch.setattr(ev, "_vahy_odhadce", lambda o: w)
    monkeypatch.setattr(ev, "SYNTETIKA_VAHY", syn)
    os.utime(w, (1_000, 1_000))  # váhy starší než syntetika
    assert ev.info_treninku("pipeline")["syntetika"] is False
    os.utime(w, None)
    os.utime(syn, (1_000, 1_000))
    assert ev.info_treninku("pipeline")["syntetika"] is None  # novější váhy bez manifestu = neznámo
    (tmp_path / "amount_x.trenink.json").write_text('{"syntetika": true, "syntetika_fotky": ["111"]}', encoding="utf-8")
    i = ev.info_treninku("pipeline")
    assert i["syntetika"] is True and i["fotky"] == ["111"] and len(i["sha"]) == 12
    assert "ANO" in ev.popis_treninku(i)
    assert ev.info_treninku("hosted")["syntetika"] is False and ev.info_treninku("hosted:v2")["syntetika"] is False


def test_report_vynecha_fotky_z_treninku_nebo_oznaci_neplatne() -> None:
    pol = [P("syn_111_v00", "x", 0.5, 0.5), P("syn_111_v01", "x", 0.2, 0.2), P("syn_222_v00", "x", 1.0, 0.0)]
    v = {"pipeline": [ev.VysledekParu(p.id, 1.0, False, "", [p]) for p in pol]}
    base = {"vahy": "m.txt", "sha": "abc", "zmeneno": "t", "pozn": ""}
    md, out, _ = ev.report(Path("syn"), v, [], True, trenink={"pipeline": {**base, "syntetika": True, "fotky": ["111"]}})
    assert [p.id for p in out["pipeline"]] == ["syn_222_v00"] and "mimo trénink (1 z 3" in md
    md2, out2, _ = ev.report(Path("syn"), v, [], True, trenink={"pipeline": {**base, "syntetika": True, "fotky": None}})
    assert len(out2["pipeline"]) == 3 and "NEPLATNÁ" in md2
    md3, _, _ = ev.report(Path("real"), v, [], False, trenink={"pipeline": {**base, "syntetika": True, "fotky": None}})
    assert "NEPLATNÁ" not in md3 and "čisté ověření" in md3


# ---------------------------------------------------------------- kontrolní sada (generované, popisky od oka)


def test_pasmo_a_pravidla() -> None:
    assert [ev.pasmo(x) for x in (0.0, 0.25, 0.26, 0.74, 0.75, None)] == ["≤25", "≤25", "25–75", "25–75", "≥75", None]
    assert ev.pravidlo_splneno("ohryzek", 0.1) and not ev.pravidlo_splneno("ohryzek", 0.3)
    assert ev.pravidlo_splneno("maslo_otevrene_plne", 0.8) and not ev.pravidlo_splneno("obal_zavreny", 0.5)
    assert ev.pravidlo_splneno("drobky", None) is False and ev.pravidlo_splneno("", 0.5) is None


def test_shoda_poradi() -> None:
    # popisky 1,0 / 0,5 / 0,0; odhad stejné pořadí → 3/3
    assert ev.shoda_poradi([(1.0, 0.9), (0.5, 0.6), (0.0, 0.1)]) == (3.0, 3)
    # prohozené dvě, remíza, chybějící, malý rozdíl popisků se nepočítá
    assert ev.shoda_poradi([(1.0, 0.2), (0.0, 0.8)]) == (0.0, 1)
    assert ev.shoda_poradi([(1.0, 0.5), (0.0, 0.5)]) == (0.5, 1)
    assert ev.shoda_poradi([(1.0, None), (0.0, 0.5)]) == (0.0, 1)
    assert ev.shoda_poradi([(0.9, 0.1), (0.85, 0.9)]) == (0.0, 0)


def test_snedeno_podil_pres_intake() -> None:
    rr = [ev.Kontrola("f", "z", "u50", "a", "a", 0.5, 0.5, "", 3000, 10), ev.Kontrola("f", "z", "u50", "b", "b", 0.5, 0.0, "", 1000, 5)]
    assert ev.snedeno_podil(rr, [0.5, 0.0]) == pytest.approx((1500 + 1000) / 4000)
    assert ev.snedeno_podil(rr, [None, 0.0]) is None


def test_kontrolni_sada_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fotky = tmp_path / "fotky"
    fotky.mkdir()
    (fotky / "Z.jpg").write_bytes(b"pred")
    gen = tmp_path / "gen"
    gen.mkdir()
    for v in ("u0", "u50", "u100"):
        (gen / f"Z__{v}.jpg").write_bytes(v.encode())
    rows = ["soubor,zdroj,varianta,datum,jidlo,dieta,receptura,slozka,zbylo_pozadovane,zbylo_okem,pravidlo"]
    for v, ok_j, ok_c, pr in (("u0", 1.0, 1.0, ""), ("u50", 0.5, 0.5, ""), ("u100", 0.0, 0.0, "ohryzek")):
        rows += [f"Z__{v}.jpg,Z,{v},2026-11-24,Sn,3,*jablko,jablko,{ok_j},{ok_j},{pr}",
                 f"Z__{v}.jpg,Z,{v},2026-11-24,Sn,3,*chléb,chléb,{ok_c},{ok_c},"]
    (gen / "popisky.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    monkeypatch.setattr(ev, "FOTKY_FNUSA", fotky)
    monkeypatch.setattr(ev, "kontext_jidla", lambda *a: [Comp("*jablko", "celek", 218, 0.3), Comp("*chléb", "kusy", 1122, 7.3)])
    monkeypatch.setattr(ev, "obohaceni", lambda *a: {})
    hodnoty = {b"u0": 0.95, b"u50": 0.4, b"u100": 0.3}
    monkeypatch.setitem(ev.ODHADCI, "pipeline", lambda pr, po, cs: [ev._schema(ev.recept(c), hodnoty[po.read_bytes()], "ok", "x") for c in cs])
    out = tmp_path / "runs"
    assert ev.main(["--data", str(gen), "--vystup", str(out)]) == 0
    md = next(out.glob("eval_fnusa_*_generovane.md")).read_text(encoding="utf-8")
    assert "generované, popisky od oka" in md
    assert "| pipeline | 6,0 / 6 (100 %)" in md  # pořadí 3 varianty × 2 složky
    assert "✗ 30 %" in md  # ohryzek s odhadem 30 % pravidlo nesplní
    assert "| 0 / 1 |" in md.split("## Pravidla")[0]  # pravidla 0 z 1


# ---------------------------------------------------------------- jen fotka po (Food Waste BB)


def test_cislo_de() -> None:
    assert ev.cislo_de("1.051,680") == pytest.approx(1051.68)
    assert ev.cislo_de("2,04") == pytest.approx(2.04) and ev.cislo_de("414") == 414.0
    assert ev.cislo_de(120) == 120.0 and ev.cislo_de(None) == 0.0 and ev.cislo_de("x") == 0.0


def test_vlm_po_odpoved_pres_schema_intake() -> None:
    sl = [{"name": "Reis", "gramy": 65.0, "kj": 272.0, "bilkoviny_g": 1.3}, {"name": "Möhre", "gramy": 80.0, "kj": 157.0, "bilkoviny_g": 0.5}]
    dobra = {"items": {k: {"category": "ostatni", "seen_after": "x", "fraction_left": f, "confidence": "medium"}
                       for k, f in (("Reis", "1"), ("Möhre", "0.3"))}}
    e = ev.odhad_z_odpovedi(sl, lambda: dobra, "x")
    assert [x.fraction_left for x in e] == [1.0, 0.3]
    volani: list[int] = []
    spatna = {"items": {"Reis": {"category": "ostatni", "seen_after": "x", "fraction_left": "1.4", "confidence": "medium"}}}
    e2 = ev.odhad_z_odpovedi(sl, lambda: volani.append(1) or spatna, "x")
    assert len(volani) == 2 and all(x.fraction_left is None and x.confidence == "unknown" for x in e2)  # 1× znovu, pak unknown
    assert "Reis: served 65 g" in ev.prompt_po(sl)
    assert [c["receptura"] for c in ev.slozky_jako_komponenty([{**sl[0]}, {**sl[0]}])] == ["Reis", "Reis (2)"]


def _parquet(tmp_path: Path) -> Path:
    import polars as pl
    d = tmp_path / "fw" / "data"
    d.mkdir(parents=True)
    pl.DataFrame({
        "bonid": [1, 1, 2],
        "image": [{"bytes": b"a", "path": "a"}, {"bytes": b"b", "path": "b"}, {"bytes": b"c", "path": "c"}],
        "Artikel": [["Reis", "Möhre"], ["Reis", "Möhre"], ["Spätzle"]],
        "Gewicht_Teller": [[100.0, 50.0], [100.0, 50.0], [200.0]],
        "Menge_Rückläufer": [[50.0, 0.0], [50.0, 0.0], [20.0]],
        "Prozent_Rückläufer": [[50.0, 0.0], [50.0, 0.0], [99.0]],
        "kj_Teller": [["1.000,0", "100"], ["1.000,0", "100"], ["800,5"]],
        "Eiweiß_Teller": [["2,0", "1"], ["2,0", "1"], ["7"]],
        "Gericht": ["Reis", "Reis", "Spätzle"],
    }).write_parquet(d / "test.parquet")
    return tmp_path / "fw"


def test_nacti_food_waste_prvni_fotka_na_bonid(tmp_path: Path) -> None:
    h: list[str] = []
    t = ev.nacti_food_waste(_parquet(tmp_path), h)
    assert [x.bonid for x in t] == [1, 2] and t[0].foto == b"a"
    assert t[0].slozky[0] == {"name": "Reis", "gramy": 100.0, "zbylo_g": 50.0, "kj": 1000.0, "bilkoviny_g": 2.0}
    assert any("nesedí Prozent" in x for x in h)  # 20/200 = 10 % vs. 99 %


def test_metriky_po_po_bonid(tmp_path: Path) -> None:
    t = ev.nacti_food_waste(_parquet(tmp_path), [])
    m = ev.metriky_po(t, {1: [0.5, 0.2], 2: [None]})
    assert m["n"] == 2 and m["neurceno"] == 1
    assert m["mae_pb"] == pytest.approx(100 * 0.1)  # talíř 1: (0 + 0,2) / 2; talíř 2 bez určené složky
    assert m["mae_g_talir"] == pytest.approx((10 + 180) / 2)  # neurčená = 1,0 → 200 g vs. 20 g
    assert m["mae_kj_talir"] == pytest.approx((0.2 * 100 + 0.9 * 800.5) / 2)


def test_jen_po_main_s_falesnym_odhadcem_a_pojistky(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    fw = _parquet(tmp_path)
    assert ev.main(["--data", str(fw), "--odhadce", "pipeline"]) == 1
    assert "nemá fotku před" in capsys.readouterr().out
    monkeypatch.setattr(ev, "VLM_PO_URL", "https://example.invalid/v1")
    assert ev.main(["--data", str(fw)]) == 1
    assert "--povolit-hosted" in capsys.readouterr().out
    monkeypatch.setattr(ev, "VLM_PO_URL", "http://127.0.0.1:1/v1")
    monkeypatch.setattr(ev, "endpoint_po_dostupny", lambda: "")
    monkeypatch.setitem(ev.ODHADCI_PO, "vlm_po", lambda foto, sl: [ev._schema(s["name"], 0.5, "medium", "x") for s in sl])
    out = tmp_path / "runs"
    assert ev.main(["--data", str(fw), "--vystup", str(out)]) == 0
    md = next(out.glob("eval_fnusa_*_jen_po.md")).read_text(encoding="utf-8")
    assert "n = 2 nezávislých talířů" in md and "| vlm_po | 2 |" in md


# ---------------------------------------------------------------- pipeline přes vrstvu za odhadcem (to_estimates)


def test_odhadce_pipeline_jde_pres_to_estimates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    import types

    import app.vision
    from app.vision.intake import LeftoverEstimate
    fake = types.ModuleType("app.vision.pipeline")
    fake.load_rgb = lambda b: b  # type: ignore[attr-defined]
    fake.analyze = lambda a, b, comps: "res"  # type: ignore[attr-defined]
    fake.to_estimates = lambda res, source: [LeftoverEstimate("*a", 0.4, 0.3, 0.55, "medium", source, "lgbm")]  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "app.vision.pipeline", fake)
    monkeypatch.setattr(app.vision, "pipeline", fake, raising=False)
    (tmp_path / "p.jpg").write_bytes(b"p")
    (tmp_path / "o.jpg").write_bytes(b"o")
    [e] = ev.odhadce_pipeline(tmp_path / "p.jpg", tmp_path / "o.jpg", [Comp("*a", "sypke", 1, 1)])
    assert (e.fraction_left, e.lo, e.hi, e.source) == (0.4, 0.3, 0.55, "vision")
    assert ev.interval(e) == (0.3, 0.55)  # kalibrovaný interval vrstvy, ne šířka podle jistoty
    cache = tmp_path / "cache"
    monkeypatch.setitem(ev.ODHADCI, "pipeline", ev.odhadce_pipeline)
    ev.spust_odhadce("pipeline", tmp_path / "p.jpg", tmp_path / "o.jpg", [Comp("*a", "sypke", 1, 1)], cache)
    assert [f.name.split("_")[0] for f in cache.iterdir()] == ["pipeline-v2"]  # staré pipeline_* se nemíchají


# ---------------------------------------------------------------- varianty hostovaného odhadu (falešný backend)


def test_varianta_env_a_docasne_env(monkeypatch: pytest.MonkeyPatch) -> None:
    import os
    assert ev.varianta_env("v2+check+crops") == {"LEFTOVER_PROMPT": "v2", "LEFTOVER_PREPROCESS": "vision",
                                                 "LEFTOVER_HINTS": "check", "LEFTOVER_CROPS": "1"}  # HINTS jen s PREPROCESS
    with pytest.raises(ValueError):
        ev.varianta_env("v3")
    assert ev.varianta_env("v1") == {"LEFTOVER_PROMPT": "v1", "LEFTOVER_PREPROCESS": ""}  # bez předkroku z .env
    monkeypatch.delenv("LEFTOVER_PROMPT", raising=False)
    monkeypatch.setenv("LEFTOVER_HINTS", "puvodni")
    with ev.docasne_env({"LEFTOVER_PROMPT": "v2", "LEFTOVER_HINTS": "check"}):
        assert (os.environ["LEFTOVER_PROMPT"], os.environ["LEFTOVER_HINTS"]) == ("v2", "check")
    assert "LEFTOVER_PROMPT" not in os.environ and os.environ["LEFTOVER_HINTS"] == "puvodni"


def test_vyber_paru_pokryje_rizikove_formy() -> None:
    kand = [("a", "f1", {"kusy"}, 3), ("b", "f1", {"kusy", "hromada"}, 1), ("c", "f2", {"polevka"}, 0),
            ("d", "f3", {"balene", "polevka"}, 2), ("e", "f4", {"maso"}, 5)]
    v = ev.vyber_paru(kand, 3)
    pokryto = set().union(*(k[2] for k in kand if k[0] in v))
    assert len(v) == 3 and set(ev.RIZIKOVE_TAGY) <= pokryto
    assert ev.vyber_paru(kand, 10)[-1] in {"a", "c", "e"} and len(ev.vyber_paru(kand, 10)) == 5


class FalesnyBackend:
    """Stejné rozhraní jako app.tray.leftovers.LlmBackend: .name a .ask(prompt, before, after) -> odpověď modelu."""
    name = "fake-gemini"

    def __init__(self) -> None:
        self.volani: list[tuple[str | None, str | None]] = []

    def ask(self, prompt: str, before: bytes, after: bytes) -> dict[str, Any]:
        import os
        self.volani.append((os.environ.get("LEFTOVER_PROMPT"), os.environ.get("LEFTOVER_HINTS")))
        f = 0.2 if os.environ.get("LEFTOVER_PROMPT") == "v2" else 0.6
        return {"items": [{"index": i, "fraction_left": f, "confidence": "high", "note": "x"} for i in (1, 2)],
                "same_tray": True, "overall_fraction_left": f, "extra_food_seen": ""}


def _gen_sada(tmp_path: Path) -> Path:
    import cv2
    import numpy as np
    fotky = tmp_path / "fotky"
    fotky.mkdir()
    gen = tmp_path / "gen"
    gen.mkdir()
    jpg = lambda v: cv2.imencode(".jpg", np.full((32, 48, 3), v, np.uint8))[1].tobytes()  # noqa: E731
    (fotky / "Z.jpg").write_bytes(jpg(200))
    rows = ["soubor,zdroj,varianta,datum,jidlo,dieta,receptura,slozka,zbylo_pozadovane,zbylo_okem,pravidlo"]
    for k, (v, z) in enumerate((("u0", 1.0), ("u50", 0.5), ("u100", 0.0))):
        (gen / f"Z__{v}.jpg").write_bytes(jpg(100 + 40 * k))
        rows += [f"Z__{v}.jpg,Z,{v},2026-11-24,Sn,3,*jablko,jablko,{z},{z},", f"Z__{v}.jpg,Z,{v},2026-11-24,Sn,3,*chléb,chléb,{z},{z},"]
    (gen / "popisky.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return gen


def _izoluj_registry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FalesnyBackend:
    monkeypatch.setattr(ev, "ODHADCI", dict(ev.ODHADCI))
    monkeypatch.setattr(ev, "POSILA_VEN", set(ev.POSILA_VEN))
    monkeypatch.setattr(ev, "CACHE_PREDPONA", dict(ev.CACHE_PREDPONA))
    monkeypatch.setattr(ev, "FOTKY_FNUSA", tmp_path / "fotky")
    monkeypatch.setattr(ev, "kontext_jidla", lambda *a: [Comp("*jablko", "celek", 218, 0.3), Comp("*chléb", "kusy", 1122, 7.3)])
    monkeypatch.setattr(ev, "obohaceni", lambda *a: {})
    ev.ODHADCI["pipeline"] = lambda pr, po, cs: [ev._schema(ev.recept(c), 0.5, "ok", "vision") for c in cs]
    for k in ("LEFTOVER_PROMPT", "LEFTOVER_HINTS", "LEFTOVER_CROPS", "LEFTOVER_PREPROCESS"):
        monkeypatch.delenv(k, raising=False)
    from app.tray import leftovers
    monkeypatch.setattr(leftovers, "_preprocess", lambda b, a, r: (None, ""))  # +check zapne PREPROCESS: bez torch v testu
    fb = FalesnyBackend()
    monkeypatch.setattr(ev, "HOSTED_BACKEND", fb)
    return fb


def test_hosted_varianty_bez_povoleni_jen_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    gen = _gen_sada(tmp_path)
    fb = _izoluj_registry(monkeypatch, tmp_path)
    assert ev.main(["--data", str(gen), "--hosted-varianty", "v1,v2+check", "--vystup", str(tmp_path / "runs")]) == 1
    out = capsys.readouterr().out
    assert "fake-gemini: 3 párů × 2 variant" in out and "nejvýš 6 volání" in out and "Nic se nevolalo" in out
    assert fb.volani == [] and not (tmp_path / "runs").exists()


def test_hosted_varianty_vedle_sebe_pres_estimate_leftovers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                           capsys: pytest.CaptureFixture[str]) -> None:
    import os
    gen = _gen_sada(tmp_path)
    fb = _izoluj_registry(monkeypatch, tmp_path)
    out = tmp_path / "runs"
    args = ["--data", str(gen), "--hosted-varianty", "v1,v2+check", "--povolit-hosted", "--vystup", str(out)]
    assert ev.main(args) == 0
    assert sorted(set(fb.volani)) == [("v1", None), ("v2", "check")] and len(fb.volani) == 6
    assert "LEFTOVER_PROMPT" not in os.environ  # varianta jen po dobu volání
    md = next(out.glob("eval_fnusa_*_generovane.md")).read_text(encoding="utf-8")
    assert "| pipeline |" in md and "| hosted:v1 |" in md and "| hosted:v2+check |" in md and "průměr" in md
    predpony = sorted({f.name.rsplit("_", 1)[0] for f in (out / "eval_fnusa_cache").iterdir()})
    assert predpony == ["hosted-v1-fake-gemini", "hosted-v2+check-fake-gemini", "pipeline-v2"]
    # druhý běh: vše z cache, backend se nevolá
    capsys.readouterr()
    assert ev.main(args) == 0 and len(fb.volani) == 6
    # --max-paru omezí počet volání
    assert ev.main([*args, "--max-paru", "2", "--bez-cache"]) == 0 and len(fb.volani) == 6 + 4


def test_prepinace_chybi_varuje(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tray = tmp_path / "app" / "tray"
    tray.mkdir(parents=True)
    (tray / "leftovers.py").write_text('os.getenv("LEFTOVER_PROMPT"); os.getenv("LEFTOVER_PREPROCESS")', encoding="utf-8")
    monkeypatch.setattr(ev, "KOREN", tmp_path)
    assert ev.prepinace_chybi() == ["LEFTOVER_CROPS", "LEFTOVER_HINTS"]


def test_pocitadlo_dotazu_tvrdy_strop_pres_behy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ev, "POCITADLO", {"soubor": None, "strop": 0, "odeslano": 0, "log": []})

    class Klient:
        odeslane: list[str] = []

        def _request_once(self, http_request: Any, stream: bool = False) -> str:
            Klient.odeslane.append(http_request.url)
            return "ok"

    class Req:
        url = "https://generativelanguage.googleapis.com/v1beta/models/x:generateContent?key=TAJNE"

    f = tmp_path / "dotazy.json"
    assert ev.nainstaluj_pocitadlo(f, 3, Klient) == 0
    k = Klient()
    assert k._request_once(Req()) == "ok" and k._request_once(Req()) == "ok"
    assert ev.nainstaluj_pocitadlo(f, 3, Klient) == 2  # druhý běh téhož dne pokračuje ze souboru, neobalí dvakrát
    k._request_once(Req())
    with pytest.raises(ev.LimitDotazu):
        k._request_once(Req())
    assert len(Klient.odeslane) == 3  # čtvrtý požadavek neodešel
    text = f.read_text(encoding="utf-8")
    assert '"odeslano": 3' in text and "TAJNE" not in text


def test_souhlasne_pary_vynecha_fotku_bez_vsech_variant() -> None:
    a = ev.Kontrola("A.jpg", "z", "u50", "r", "r", 0.5, 0.5, "", 1, 1, {"hosted:v1": 0.4, "hosted:v2": 0.5})
    b = ev.Kontrola("B.jpg", "z", "u75", "r", "r", 0.25, 0.25, "", 1, 1, {"hosted:v1": 0.3, "hosted:v2": None}, {"hosted:v2"})
    c = ev.Kontrola("C.jpg", "z", "u0", "r", "r", 1.0, 1.0, "", 1, 1, {"hosted:v1": None, "hosted:v2": 1.0})  # unknown, ne chyba
    h: list[str] = []
    assert [r.soubor for r in ev.souhlasne_pary([a, b, c], ["hosted:v1", "hosted:v2"], h)] == ["A.jpg", "C.jpg"]
    assert "VYNECHÁNO 1 fotek" in h[0] and "B.jpg" in h[0]
    assert len(ev.souhlasne_pary([a, b, c], [], [])) == 3


def test_v2_bez_kontextu_jen_po_dobu_volani(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.tray import leftovers
    gen = _gen_sada(tmp_path)
    fb = _izoluj_registry(monkeypatch, tmp_path)
    puvodni = leftovers._meal_context
    videno: list[object] = []
    puvodni_build = leftovers.build_prompt_v2
    monkeypatch.setattr(leftovers, "build_prompt_v2", lambda r, ctx=None: videno.append(ctx) or puvodni_build(r, ctx))
    out = tmp_path / "runs"
    assert ev.main(["--data", str(gen), "--hosted-varianty", "v2-bezkontextu", "--povolit-hosted", "--vystup", str(out),
                    "--pary", "Z__u50.jpg,Z__u100.jpg"]) == 0
    assert videno == [None, None] and len(fb.volani) == 2  # jen vybrané páry, kontext None
    assert leftovers._meal_context is puvodni  # vráceno
    md = next(out.glob("eval_fnusa_*_generovane.md")).read_text(encoding="utf-8")
    assert "hosted:v2-bezkontextu" in md and "Fotek 2" in md
