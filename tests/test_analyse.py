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


def test_pas_de_noms_d_auteurs_dans_les_fichiers_produits():
    header = (ROOT / "data/reviews_clean.csv").open(encoding="utf-8-sig").readline()
    assert "userName" not in header
    assert "userName" not in (ROOT / "docs/data.js").read_text(encoding="utf-8")
