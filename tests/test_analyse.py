"""Le programme d'analyse calcule-t-il ce qu'il annonce ?"""
import json
import shutil

import analyze_reviews as A
import pandas as pd
import pytest
from conftest import ROOT


def test_phrases_temoins():
    A.check_lexicon()


def test_fiabilite_du_classement_par_sujet():
    """Garde-fou : une modification du lexique ne doit pas dégrader la qualité mesurée."""
    q = A.lexicon_quality("verification")
    assert q["n_reviews"] == 100
    assert q["precision"] >= 78, q
    assert q["recall"] >= 86, q


def test_sujets_des_avis_temoins_connus():
    gold = pd.read_csv(ROOT / "analysis/avis_temoins.csv", keep_default_na=False)
    names = {t for cell in gold["themes"] for t in cell.split(" + ")} - {""}
    assert names <= set(A.THEMES), "sujet mal orthographié dans avis_temoins.csv"


@pytest.mark.parametrize("text, expected", [
    ("je narrive pas", "je n'arrive pas"),
    ("je n arrive pas", "je n'arrive pas"),
    ("l application", "l'application"),
    ("mon compte est actif", "mon compte est actif"),
])
def test_apostrophes(text, expected):
    assert A.fix_apostrophes(text) == expected


def test_motifs_trop_proches_a_egalite():
    # A : 30 avis, B : 28, C : 5, sans recouvrement → A et B indépartageables, C nettement derrière
    rows = [(True, False, False)] * 30 + [(False, True, False)] * 28 + [(False, False, True)] * 5
    result = A.main_complaint(pd.DataFrame(rows, columns=["A", "B", "C"]), ["A", "B", "C"])
    assert result["theme"] == "A"
    assert result["ties"] == ["B"]


# ── Mini-jeu de données : on fait tourner toute l'analyse dans un dossier temporaire ──
def run(tmp_path, monkeypatch, raw: pd.DataFrame | None = None) -> dict:
    for folder in ("data", "analysis", "docs"):
        (tmp_path / folder).mkdir()
    shutil.copy(ROOT / "analysis/avis_temoins.csv", tmp_path / "analysis")
    target = tmp_path / "data/all_playstore_reviews.csv"
    if raw is None:
        shutil.copy(ROOT / "data/all_playstore_reviews.csv", target)
    else:
        raw.to_csv(target, index=False)
    monkeypatch.setattr(A, "ROOT", tmp_path)
    A.main()
    return json.loads((tmp_path / "analysis/aggregates.json").read_text(encoding="utf-8"))


def fake_reviews(app: str, n: int) -> pd.DataFrame:
    days = pd.date_range("2025-01-01", periods=n, freq="D")
    return pd.DataFrame({
        "reviewId": [f"{app}-{i}" for i in range(n)], "score": [1, 5] * (n // 2), "content": "très bonne appli",
        "at": days.strftime("%Y-%m-%dT%H:%M:%S"), "replyContent": "", "appVersion": "1.0",
        "thumbsUpCount": 0, "app_id": app, "app_name": app})


def test_plafond_detecte_meme_si_un_avis_est_vide(tmp_path, monkeypatch):
    """MyBOA : 5 000 avis collectés dont 1 vide. L'appli a bien atteint le plafond."""
    monkeypatch.setattr(A, "CAP_PER_APP", 40)
    capped, small = fake_reviews("MyBOA", 40), fake_reviews("Wave", 20)
    capped.loc[3, "content"] = ""
    agg = run(tmp_path, monkeypatch, pd.concat([capped, small]))
    assert agg["data_quality"]["capped_apps"] == ["MyBOA"]
    assert agg["data_quality"]["empty_or_undated_removed"] == 1


def test_un_avis_null_est_un_vrai_avis(tmp_path, monkeypatch):
    raw = fake_reviews("Wave", 40)
    raw.loc[0, "content"], raw.loc[1, "content"] = "null", "NA"
    assert run(tmp_path, monkeypatch, raw)["kpis"]["total_reviews"] == 40


def test_application_inconnue_refusee(tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="Nouvelle Banque"):
        run(tmp_path, monkeypatch, fake_reviews("Nouvelle Banque", 10))


def test_fichiers_publies_a_jour(tmp_path, monkeypatch):
    """Les fichiers du dépôt doivent être ceux que produit le code actuel."""
    run(tmp_path, monkeypatch)
    for name in ("analysis/aggregates.json", "docs/data.js", "data/reviews_clean.csv"):
        same = (tmp_path / name).read_bytes() == (ROOT / name).read_bytes()
        assert same, f"{name} n'est plus à jour : relancez python analysis/analyze_reviews.py"


# ── Tendances ──
def test_marge_d_erreur_d_un_ecart():
    before, after = pd.Series([1, 5] * 50), pd.Series([1, 5, 5, 5] * 25)
    d, lo, hi = A.mean_diff(before, after)
    assert (round(d, 2), round(lo, 2), round(hi, 2)) == (1.0, 0.48, 1.52)
    d, lo, hi = A.mean_diff(before[:10], after[:12])      # même écart, trop peu d'avis pour conclure
    assert round(d, 2) == 1.0 and lo < 0 < hi


def test_une_tendance_affichee_exclut_le_hasard(agg):
    with_trend = [a for a in agg["by_app"] if a["trend"] is not None]
    assert with_trend
    for a in with_trend:
        assert a["trend_lo"] <= a["trend"] <= a["trend_hi"], a["app_name"]
        if a["trend_clear"]:
            assert a["trend_lo"] >= 0 or a["trend_hi"] <= 0, a["app_name"]
            assert abs(a["trend"]) >= A.TREND_MIN_CHANGE, a["app_name"]


# ── Avis cités sur le tableau de bord ──
def test_reperage_des_coordonnees():
    for text in ("appelez-moi au 90 12 34 56", "écrivez à moi@exemple.com", "voir https://exemple.com"):
        assert A.CONTACT_RE.search(text), text
    assert not A.CONTACT_RE.search("Depuis 2024 on me prélève 5000 FCFA, 3 fois en 2 jours")


def test_aucune_citation_publiee_ne_contient_de_coordonnees(agg):
    assert set(agg["app_quotes"]) <= {a["app_name"] for a in agg["by_app"]}
    quotes = [q for qs in agg["verbatims"].values() for q in qs]
    quotes += [q for a in agg["app_quotes"].values() for q in a["neg"] + a["pos"]]
    assert len(quotes) > 50
    for q in quotes:
        assert not A.CONTACT_RE.search(q["text"]), q["text"]


# ── Noms des auteurs ──
@pytest.fixture(scope="module")
def mask_names():
    """La fonction d'anonymisation du notebook de collecte."""
    nb = json.loads((ROOT / "notebooks/scrape_playstore_reviews.ipynb").read_text(encoding="utf-8"))
    cells = ["".join(c["source"]) for c in nb["cells"]]
    env: dict = {}
    exec(next(c for c in cells if c.startswith("# 3 bis. Anonymisation")), env)
    return env["mask_names"]


@pytest.mark.parametrize("reply, user, expected", [
    ("Hello Aïcha, Thanks for the rating.", "Aicha Test", "Hello [nom], Thanks for the rating."),
    ("Chère Aïcha Test, merci.", "Un utilisateur de Google", "Chère [nom], merci."),
    ("Bonjour Aïcha Test Nous vous présentons nos excuses.", "Aïcha Test",
     "Bonjour [nom] Nous vous présentons nos excuses."),
    ("Merci de nous avoir contacté Aïcha Test. À bientôt.", "Autre Pseudo",
     "Merci de nous avoir contacté [nom]. À bientôt."),
    ("Cher client, merci pour votre avis.", "Merci Client", "Cher client, merci pour votre avis."),
    ("Bonjour, merci pour votre feedback.", "Aïcha Test", "Bonjour, merci pour votre feedback."),
    ("Bonjour , nous vous remercions.", "Aïcha Test", "Bonjour , nous vous remercions."),
])
def test_noms_masques_dans_les_reponses(mask_names, reply, user, expected):
    assert mask_names("Très bien", reply, user) == ("Très bien", expected)


@pytest.mark.parametrize("content, user, expected", [
    ("je suis aicha test, bonne appli", "Aïcha TEST", "je suis [nom], bonne appli"),
    ("je suis Aïcha Lato Testeur, mon compte est bloqué", "Testeur Aïcha", "je suis [nom], mon compte est bloqué"),
    ("Aïcha testeur", "Aïcha B", "[nom]"),                            # avis réduit à une signature
    ("je suis Aïcha, bravo", "Aïcha Testeur", "je suis [nom], bravo"),  # court, mais il dit quelque chose
    ("Super appli, merci", "Super Aïcha", "Super appli, merci"),      # mots courants présents dans un pseudo
    ("Vive Amana pour toujours", "Amana Aïcha", "Vive Amana pour toujours"),
])
def test_noms_masques_quand_l_auteur_signe(mask_names, content, user, expected):
    assert mask_names(content, None, user) == (expected, None)


@pytest.mark.parametrize("path", ["data/all_playstore_reviews.csv", "data/reviews_clean.csv"])
def test_aucun_nom_d_auteur_dans_les_fichiers_publies(path):
    df = pd.read_csv(ROOT / path, keep_default_na=False)
    assert "userName" not in df.columns
    greeted = df["replyContent"].str.extract(r"^\s*Hello ([^,!.\n]{1,40})[,!.]")[0].dropna()
    assert len(greeted) > 4000
    left = {x for x in greeted if "[nom]" not in x} - {"Merci", "You", "Ami"}     # pseudos qui ne sont pas des noms
    assert not left, "réponses qui nomment encore l'auteur"
