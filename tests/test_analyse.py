"""Les calculs : lexique des thèmes, outils statistiques, repérage des collectes plafonnées."""
import json

import pandas as pd
import pytest

import analyze_reviews as A
from conftest import ROOT


@pytest.mark.parametrize("sentence, must, must_not", A.LEXICON_TESTS, ids=[s for s, _, _ in A.LEXICON_TESTS])
def test_phrases_temoins(sentence, must, must_not):
    found = A.themes_of(sentence)
    assert must <= found, "sujet attendu non détecté"
    assert not found & must_not, "sujet détecté à tort"


def test_normalize_unifie_accents_et_apostrophes():
    assert A.normalize("  L’Écran   s`est BLOQUÉ ") == "l'ecran s'est bloque"


def test_wilson():
    lo, hi = A.wilson(10, 100)
    assert (round(lo, 1), round(hi, 1)) == (5.5, 17.4)      # valeurs de référence de la méthode
    assert A.wilson(0, 10)[0] == 0 and A.wilson(10, 10)[1] == 100


def test_ecart_net_seulement_si_la_fourchette_exclut_zero():
    before, after = pd.Series([1, 5] * 10), pd.Series([1, 5] * 9 + [5, 5])
    d, lo, hi = A.mean_diff(before, after)                  # +0,2 point, mais très peu d'avis
    assert d == pytest.approx(0.2) and lo < 0 < hi
    d, lo, hi = A.mean_diff(pd.concat([before] * 200), pd.concat([after] * 200))
    assert d == pytest.approx(0.2) and lo > 0               # même écart, beaucoup d'avis


def test_une_app_au_plafond_reste_plafonnee_apres_nettoyage():
    raw = pd.DataFrame({"app_name": ["Pleine"] * (A.CAP_PER_APP - 1) + ["Petite"] * 100})
    assert A.capped_apps(raw) == {"Pleine"}


def test_citation_sans_coordonnees_ni_nom():
    for text in ("appelez-moi au 90 12 34 56", "écrivez à moi@exemple.com", "voir https://exemple.com"):
        assert A.CONTACT_RE.search(text), text
    assert not A.CONTACT_RE.search("Depuis 2024 on me prélève 5000 FCFA, 3 fois en 2 jours")


def test_aucune_citation_publiee_ne_contient_de_coordonnees(agg):
    quotes = [q for qs in agg["verbatims"].values() for q in qs]
    quotes += [q for a in agg["app_quotes"].values() for q in a["neg"] + a["pos"]]
    assert quotes
    for q in quotes:
        assert not A.CONTACT_RE.search(q["text"]), q["text"]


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
    ("Bonjour Aïcha Test Nous vous présentons nos excuses.", "Aïcha Test", "Bonjour [nom] Nous vous présentons nos excuses."),
    ("Merci de nous avoir contacté Aïcha Test. À bientôt.", "Autre Pseudo", "Merci de nous avoir contacté [nom]. À bientôt."),
    ("Cher client, merci pour votre avis.", "Merci Client", "Cher client, merci pour votre avis."),
    ("Bonjour, merci pour votre feedback.", "Aïcha Test", "Bonjour, merci pour votre feedback."),
    ("Bonjour , nous vous remercions.", "Aïcha Test", "Bonjour , nous vous remercions."),
])
def test_noms_masques_dans_les_reponses(mask_names, reply, user, expected):
    assert mask_names("Très bien", reply, user) == ("Très bien", expected)


def test_nom_masque_quand_l_auteur_signe(mask_names):
    assert mask_names("je suis aicha test, bonne appli", None, "Aïcha TEST") == ("je suis [nom], bonne appli", None)


@pytest.mark.parametrize("path", ["data/all_playstore_reviews.csv", "data/reviews_clean.csv"])
def test_aucun_nom_d_auteur_dans_les_fichiers_publies(path):
    df = pd.read_csv(ROOT / path)
    assert "userName" not in df.columns
    greeted = df["replyContent"].dropna().str.extract(r"^\s*Hello ([^,!.\n]{1,40})[,!.]")[0].dropna()
    assert len(greeted) > 4000
    left = {x for x in greeted if "[nom]" not in x} - {"Merci", "You", "Ami"}     # pseudos qui ne sont pas des noms
    assert not left, "réponses qui nomment encore l'auteur"


def test_tendances_coherentes(agg):
    for a in agg["by_app"]:
        if a["trend"] is not None:
            assert a["trend_lo"] <= a["trend"] <= a["trend_hi"]
            if a["trend_clear"]:
                assert a["trend_lo"] >= 0 or a["trend_hi"] <= 0, a["app_name"]


def test_chaque_app_est_dans_une_categorie_connue(agg):
    """Un renommage d'app dans le notebook la ferait basculer en silence dans « Mobile Money »."""
    assert A.BANKS <= {a["app_name"] for a in agg["by_app"]}
