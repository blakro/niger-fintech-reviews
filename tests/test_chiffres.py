"""Les chiffres écrits à la main (README, rapport, tableau de bord) correspondent-ils aux données ?

Chaque test reconstruit la phrase ou la ligne de tableau attendue à partir de analysis/aggregates.json.
En cas d'échec, le message donne le texte à recopier.
"""
import re
from decimal import ROUND_HALF_UP, Decimal

import pytest
from conftest import ROOT


def text(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8").replace("\u00a0", " ").replace("\u202f", " ")


def fr(x, nd: int = 0) -> str:
    """1234.5 → « 1 234,5 » (arrondi commercial, comme le tableau de bord)."""
    q = Decimal(str(x)).quantize(Decimal(1).scaleb(-nd), ROUND_HALF_UP)
    return f"{q:,}".replace(",", " ").replace(".", ",")


def signed(x) -> str:
    """0.87 → « +0,87 »"""
    return ("+" if x > 0 else "−" if x < 0 else "") + fr(abs(x), 2)


def check(name: str, expected: list[str]) -> None:
    content = text(name).replace("**", "")
    missing = [e for e in expected if e not in content]
    assert not missing, f"À mettre à jour dans {name} :\n  " + "\n  ".join(missing)


@pytest.fixture(scope="module")
def v(agg):
    return {"k": agg["kpis"], "q": agg["lexicon_quality"],
            "app": {a["app_name"]: a for a in agg["by_app"]},
            "cat": {c["category"]: c for c in agg["by_category"]},
            "theme": {t["theme"]: t for t in agg["themes"]}}


def test_rapport_chiffres_cles(v):
    k, bk, mm, q = v["k"], v["cat"]["Banque"], v["cat"]["Mobile Money"], v["q"]
    n_neg = sum(a["n_neg"] for a in v["app"].values())
    check("report/rapport_business.md", [
        f"ce que disent {fr(k['total_reviews'])} avis Google Play",
        f"| Avis analysés | {fr(k['total_reviews'])} ({k['n_apps']} applications) |",
        f"| Note moyenne globale | {fr(k['avg_score'], 2)} / 5 |",
        f"| Avis négatifs (1–2★) | {fr(k['pct_negative'], 1)} % ({fr(n_neg)} avis) |",
        f"| Avis positifs (4–5★) | {fr(k['pct_positive'], 1)} % |",
        f"| {fr(k['neg_with_theme'])} % ({fr(k['neg_with_theme_long'])} % si l'on exclut les avis très courts) |",
        f"| Avis négatifs ayant reçu une réponse de l'entreprise | {fr(k['reply_rate_neg'])} % |",
        f"| … dont messages types (copier-coller) | {fr(k['templated_reply_share'])} % |",
        f"| {fr(mm['avg'], 2)} vs {fr(bk['avg'], 2)} |",
        f"| {fr(mm['window']['avg'], 2)} vs {fr(bk['window']['avg'], 2)} |",
        f"| Mobile Money | {fr(mm['avg'], 2)} ({fr(mm['pct_neg'], 1)} % négatifs) "
        f"| {fr(mm['window']['avg'], 2)} ({fr(mm['window']['pct_neg'], 1)} % négatifs) |",
        f"| Banque | {fr(bk['avg'], 2)} ({fr(bk['pct_neg'], 1)} % négatifs) "
        f"| {fr(bk['window']['avg'], 2)} ({fr(bk['window']['pct_neg'], 1)} % négatifs) |",
        f"plus de la moitié des plaintes bancaires ({fr(k['neg_entry_bk'])} %)",
        f"{fr(100 - k['neg_with_theme_mm'])} % des avis négatifs ne citent aucun motif précis",
        f"contre {fr(100 - k['neg_with_theme_bk'])} % côté banques",
        f"{fr(q['recall'])} % des sujets présents sont retrouvés et {fr(q['precision'])} % des sujets détectés",
    ])


def test_rapport_classement(v):
    content = text("report/rapport_business.md").replace("**", "")
    for a in v["app"].values():
        if a["ranked"]:
            row = (f"| {a['app_name']} | {a['cat']} | {fr(a['reviews'])} | {fr(a['avg'], 2)} "
                   f"| {fr(a['adj'], 2)} | {fr(a['pct_neg'], 1)} % |")
            trend = ("n.d." if a["trend"] is None else signed(a["trend"]) if a["trend_clear"] else "pas net")
            assert re.search(re.escape(f"{row} {trend}") + "¹? \\|", content), f"Ligne attendue : {row} {trend} |"


def test_rapport_tendances(v):
    """Le rapport n'annonce comme établies que les hausses qui se distinguent du hasard."""
    clear = [a for a in v["app"].values() if a["trend_clear"]]
    assert {a["app_name"] for a in clear} == {"Coris Money V2", "Amanata", "My Nita"} \
        and all(a["trend"] > 0 for a in clear), "Tendances nettes modifiées : revoir la partie 1 du rapport"
    coris, amanata = v["app"]["Coris Money V2"], v["app"]["Amanata"]
    check("report/rapport_business.md", [
        f"Coris Money V2 ({signed(coris['trend'])}, marge d'erreur de {signed(coris['trend_lo'])} à {signed(coris['trend_hi'])})",
        f"Amanata ({signed(amanata['trend'])}, de {signed(amanata['trend_lo'])} à {signed(amanata['trend_hi'])})",
        *[f"{app} ({signed(v['app'][app]['trend'])}" for app in ("My Nita", "CCP Mobile", "Ecobank Mobile", "Atlantique Mobile")],
    ])


def test_rapport_sujets(v):
    lines = text("report/rapport_business.md").replace("**", "").splitlines()
    for t in v["theme"].values():
        if t["positive"]:
            check("report/rapport_business.md",
                  [f"{fr(t['n'])} avis la mentionnent, avec une note moyenne de {fr(t['avg'], 2)}"])
            continue
        end = (f"| {fr(t['share_of_neg'], 1)} % | {fr(t['share_of_neg_bk'], 1)} % "
               f"| {fr(t['share_of_neg_mm'], 1)} % | {fr(t['avg'], 2)} |")
        assert any(li.startswith(f"| {t['theme']}") and li.endswith(end) for li in lines), \
            f"Ligne attendue : | {t['theme']} {end}"


def test_rapport_premier_motif(v):
    """Un premier motif n'est annoncé comme tel que s'il se détache vraiment des autres."""
    clear = {"Ecobank Mobile": "l'accès au compte", "BSIC NET": "l'accès au compte",
             "My Airtel": "les forfaits et bonus", "Wave": "les transactions"}
    label = {"Connexion / Accès": "l'accès au compte", "Forfaits / Bonus": "les forfaits et bonus",
             "Transactions / Argent": "les transactions"}
    found = {a["app_name"]: label.get(a["top_pain"]["theme"]) for a in v["app"].values()
             if a["ranked"] and a["top_pain"] and not a["top_pain"]["ties"]}
    assert found == clear, "La liste des premiers motifs nets a changé : revoir la partie 3 du rapport"
    check("report/rapport_business.md",
          [f"- {app} : {what} ({fr(v['app'][app]['top_pain']['pct'])} %" for app, what in clear.items()])


def test_readme(v):
    k, bk, mm, q = v["k"], v["cat"]["Banque"], v["cat"]["Mobile Money"], v["q"]
    eco, airtel = v["app"]["Ecobank Mobile"], v["app"]["My Airtel"]
    n_neg = sum(a["n_neg"] for a in v["app"].values())
    check("README.md", [
        f"{fr(k['total_reviews'])} avis", f"{k['n_apps']} applications",
        f"{fr(mm['avg'], 1)}/5 contre {fr(bk['avg'], 1)}/5",
        f"({fr(mm['window']['avg'], 1)} contre {fr(bk['window']['avg'], 1)})",
        f"({fr(100 * eco['n_neg'] / n_neg)} %) de toutes les plaintes",
        f"près d'1 avis négatif sur 3 ({fr(v['theme']['Connexion / Accès']['share_of_neg'])} %)",
        f"({fr(airtel['top_pain']['pct'])} % de ses avis négatifs)",
        f"répondent à {fr(k['reply_rate_neg'])} % des avis négatifs, mais {fr(k['templated_reply_share'])} %",
        f"Ils représentent {fr(k['pct_short'])} % des avis",
        f"retrouve {fr(q['recall'])} %", f"{fr(q['precision'])} % des sujets qu'il annonce sont corrects",
    ])


def test_exemples_de_versions(agg):
    """« Trois exemples à retenir » du tableau de bord et partie 4 du rapport."""
    avg = {app: {x["version"]: x["avg"] for x in vs} for app, vs in agg["versions"].items()}
    atl, boa, eco = avg["Atlantique Mobile"], avg["MyBOA"], avg["Ecobank Mobile"]
    assert (fr(atl["1.8.0"], 1), fr(atl["1.9.0"], 1)) == ("3,1", "4,4")
    assert (fr(boa["2.5.4"], 1), fr(boa["2.6.0"], 1)) == ("2,3", "4,2")
    assert (fr(eco["3.4.6"], 1), fr(eco["4.0.4"], 1)) == ("3,3", "2,4")
    v4 = [x for name, x in eco.items() if name.startswith("4.")]
    assert len(v4) == 23 and max(v4) == eco["4.3.5"] < 3.2
