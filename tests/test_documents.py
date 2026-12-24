"""Les chiffres ÉCRITS À LA MAIN correspondent-ils toujours aux données ?

Le tableau de bord lit ses chiffres dans docs/data.js, mais le rapport, le README et la note
« Trois exemples à retenir » contiennent des phrases rédigées. Un test qui échoue ici après une
nouvelle collecte n'est pas un bug : il indique la phrase à mettre à jour, et sa nouvelle valeur.
"""
import json
import re
from decimal import ROUND_HALF_UP, Decimal

import pytest

from conftest import ROOT


def read(path: str) -> str:
    text = (ROOT / path).read_text(encoding="utf-8").replace("\\'", "'")
    return re.sub(r"[\u00a0\u202f]", " ", text)


REPORT, README, DASHBOARD = read("report/rapport_business.md"), read("README.md"), read("docs/index.html")


def nf(x, d=0) -> str:
    """1234.5 → « 1 234,5 ». Arrondi au plus proche, 42,5 → 43, comme le navigateur (Python donnerait 42)."""
    x = Decimal(str(x)).quantize(Decimal(1).scaleb(-d), ROUND_HALF_UP)
    return f"{x:,}".replace(",", " ").replace(".", ",")


def pc(x, d=0) -> str:
    return nf(x, d) + " %"


def cells(row: str) -> list[str]:
    """Cellules d'une ligne de tableau Markdown, sans gras ni appels de note."""
    return [re.sub(r"[*¹²]", "", c).strip() for c in row.strip().strip("|").split("|")]


def table_row(section: str, first_cell: str) -> list[str]:
    part = REPORT.split(section, 1)[1].split("\n## ", 1)[0]
    rows = [cells(line) for line in part.splitlines() if line.startswith("|")]
    found = [r for r in rows if r[0].startswith(first_cell)]
    assert found, f"« {first_cell} » absent du tableau « {section} »"
    return found[0]


def says(text: str, *expected: str) -> None:
    for e in expected:
        assert e in text, f"introuvable : « {e} »"


@pytest.fixture(scope="module")
def cat(agg):
    return {c["category"]: c for c in agg["by_category"]}


def test_chiffres_cles(agg, cat):
    k, dq, f = agg["kpis"], agg["data_quality"], agg["facts"]
    bk, mm = cat["Banque"], cat["Mobile Money"]
    n_neg = sum(a["n_neg"] for a in agg["by_app"])
    says(REPORT, f"ce que disent {nf(k['total_reviews'])} avis", f"| Note moyenne globale | {nf(k['avg_score'], 2)} / 5 |",
         f"{pc(k['pct_negative'], 1)} ({nf(n_neg)} avis)", f"| {pc(k['pct_positive'], 1)} |",
         f"| {pc(k['neg_with_theme'])} ({pc(k['neg_with_theme_long'])} si l'on exclut",
         f"ayant reçu une réponse de l'entreprise | {pc(k['reply_rate_neg'])} |", f"(copier-coller) | {pc(k['templated_reply_share'])} |",
         f"toute la période | {nf(mm['avg'], 2)} vs {nf(bk['avg'], 2)} |",
         f"(mars → juillet 2026) | {nf(mm['window']['avg'], 2)} vs {nf(bk['window']['avg'], 2)} |",
         f"{nf(f['banks_without_top_avg'], 2)}/5 sur toute la période et à {nf(f['banks_without_top_window_avg'], 2)}/5",
         f"passe, elle, de {pc(bk['pct_neg'])} à {pc(bk['window']['pct_neg'])}",
         f"atteignent ce plafond : {', '.join(dq['capped_apps'])}.")
    says(README, f"**{nf(k['total_reviews'])} avis**", f"{nf(dq['raw_rows'])} lignes",
         f"{nf(mm['avg'], 1)}/5 contre {nf(bk['avg'], 1)}/5", f"({nf(mm['window']['avg'], 1)} contre {nf(bk['window']['avg'], 1)})",
         f"près de la moitié ({pc(f['most_complained_share'])})", f"sur 3 ({pc(agg['themes'][0]['share_of_neg'])})",
         f"répondent à {pc(k['reply_rate_neg'])} des avis négatifs, mais {pc(k['templated_reply_share'])}")


def test_tableau_du_classement(agg):
    ranked = [a for a in agg["by_app"] if a["ranked"]]
    for a in ranked:
        trend = "n.d." if a["trend"] is None else "pas net" if not a["trend_clear"] else f"{a['trend']:+.2f}".replace(".", ",")
        assert table_row("## 1. Classement", a["app_name"]) == [
            a["app_name"], a["cat"], nf(a["reviews"]), nf(a["avg"], 2), nf(a["adj"], 2), pc(a["pct_neg"], 1), trend,
            "—" if a["window_avg"] is None else nf(a["window_avg"], 2)]
    order = [cells(line)[0] for line in REPORT.split("## 1. Classement")[1].split("\n## ")[0].splitlines() if line.startswith("|")][2:]
    assert order == [a["app_name"] for a in sorted(ranked, key=lambda a: -a["adj"])]


def test_tableau_des_sujets(agg):
    for t in agg["themes"]:
        if not t["positive"]:
            assert table_row("## 3. Pourquoi", t["theme"])[1:] == [
                pc(t["share_of_neg"], 1), pc(t["share_of_neg_bk"], 1), pc(t["share_of_neg_mm"], 1), nf(t["avg"], 2)]
        assert f"| {t['theme']} " in README, f"« {t['theme']} » absent du README"


def test_premier_motif_par_application(agg):
    top = {a["app_name"]: a["top_pain"] for a in agg["by_app"] if a["top_pain"]}
    expected = {"BSIC NET": "Connexion / Accès", "Ecobank Mobile": "Connexion / Accès", "Coris Money V2": "Connexion / Accès",
                "Amanata": "Connexion / Accès", "Atlantique Mobile": "Bugs / Plantages", "My KEAZ (Orabank)": "Inscription / Activation",
                "MyBOA": "Transactions / Argent", "Wave": "Transactions / Argent", "My Nita": "Transactions / Argent",
                "My Airtel": "Forfaits / Bonus"}
    assert {a: top[a]["theme"] for a in expected} == expected
    says(REPORT, *(f"{name} ({pc(top[app]['pct'])}" for name, app in {
        "BSIC NET": "BSIC NET", "Ecobank": "Ecobank Mobile", "Coris Money": "Coris Money V2", "Amanata": "Amanata",
        "Atlantique Mobile": "Atlantique Mobile", "My KEAZ": "My KEAZ (Orabank)", "MyBOA": "MyBOA", "Wave": "Wave",
        "My Nita": "My Nita", "My Airtel": "My Airtel"}.items()))


def test_my_airtel_et_les_forfaits(agg, clean):
    row = {r["app"]: r["values"] for r in agg["theme_matrix"]}
    share = row["My Airtel"]["Forfaits / Bonus"]
    says(REPORT, f"où {pc(share)} des plaintes visent les forfaits", f"représentent {pc(share)} de ses plaintes")
    says(README, f"(« roue de la chance ») : {pc(share)} de ses avis négatifs")
    assert 2 <= share / row["My Airtel"]["Transactions / Argent"] < 2.5                     # « deux fois plus »
    assert max(v["Forfaits / Bonus"] for a, v in row.items() if a != "My Airtel") < 5       # « aucune autre ne dépasse 5 % »
    g = clean[(clean["app_name"] == "My Airtel") & (clean["score"] <= 2) & clean["Forfaits / Bonus"]]
    says(REPORT, f"Plus de la moitié de ces {len(g)} avis")
    assert g["content"].str.contains(r"roue|bonus|cadeau|r[ée]compense", case=False).mean() > .5


def test_familles_de_plaintes(agg):
    f = agg["facts"]
    says(REPORT, f"plaintes bancaires ({pc(f['entry_share_bk'])})",
         f"et {pc(f['no_theme_mm'])} des avis négatifs ne citent aucun motif précis (« nul », « décevant »), contre {pc(f['no_theme_bk'])}")


def test_reponses_des_entreprises(agg):
    for a in agg["by_app"]:
        if a["app_name"] in ("My Airtel", "Ecobank Mobile", "MyBOA", "Atlantique Mobile"):
            row = table_row("## 5. Répondre", a["app_name"])
            assert (row[1], row[2], row[4]) == (nf(a["n_neg"]), pc(a["reply_neg"]), nf(a["avg"], 2))
            assert pc(a["templated"]) in row[3]


def test_effet_des_versions(agg, clean):
    v = {app: {x["version"]: x for x in vs} for app, vs in agg["versions"].items()}
    # Ecobank : 3.4.x ≈ 3,3 → 4.0.4 = 2,4, puis jamais 3,2
    v4 = [x for k, x in v["Ecobank Mobile"].items() if k.startswith("4.")]
    best = max(v4, key=lambda x: x["avg"])
    assert nf(v["Ecobank Mobile"]["4.0.4"]["avg"], 1) == "2,4" and best["avg"] < 3.2
    says(REPORT, f"Sur les {len(v4)} versions 4.x", f"(meilleure : {best['version']}, à {nf(best['avg'], 2)})")
    # Atlantique 1.9.0 et MyBOA 2.6.0 : saut par rapport à la version précédente
    for app, version, before, after in (("Atlantique Mobile", "1.9.0", "3,1", "4,4"), ("MyBOA", "2.6.0", "2,3", "4,2")):
        keys = list(v[app])
        assert nf(v[app][version]["avg"], 1) == after
        assert nf(v[app][keys[keys.index(version) - 1]]["avg"], 1) == before
        for text in (REPORT, DASHBOARD):
            assert re.search(rf"{version}[^.]*\([^)]*\)[^.]*la note[^.]*de {before} à {after}", text), f"{app} {version}"
    # Nombre de plaintes par trimestre
    neg = clean[clean["score"] <= 2]
    q = neg.groupby(["app_name", neg["at"].dt.to_period("Q").astype(str)]).size()
    at23, at24 = (q["Atlantique Mobile"][[f"{y}Q{i}" for i in range(1, 5)]] for y in (2023, 2024))
    sentence = f"de {at23.min()} à {at23.max()} par trimestre en 2023, de {at24.min()} à {at24.max()} en 2024"
    boa = q["MyBOA"]
    assert 35 <= boa[["2023Q2", "2023Q3", "2023Q4"]].mean() <= 45                            # « une quarantaine »
    assert 15 <= boa[[k for k in boa.index if "2024Q1" <= k <= "2026Q2"]].mean() <= 25       # « une vingtaine »
    for text in (REPORT, DASHBOARD):
        says(text, sentence, f"de {boa['2022Q4']} au dernier trimestre 2022")


def test_data_js_et_aggregates_identiques(agg):
    js = (ROOT / "docs/data.js").read_text(encoding="utf-8")
    assert json.loads(js.split("window.D = ", 1)[1].rstrip().rstrip(";")) == agg
