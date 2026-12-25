"""Analyse des avis Google Play — Mobile Money & Banques au Niger.

Entrées : data/all_playstore_reviews.csv  (produit par notebooks/scrape_playstore_reviews.ipynb)
          analysis/avis_temoins.csv       300 avis négatifs annotés à la main (mesure du lexique)
Sorties : data/reviews_clean.csv          un avis par ligne, enrichi (thèmes, sentiment, longueur…)
          analysis/aggregates.json        tous les indicateurs calculés
          docs/data.js                    les mêmes indicateurs, lus par le dashboard (docs/index.html)

Usage   : python analysis/analyze_reviews.py

Le script est organisé en 5 étapes :
  1. Paramètres            — les réglages de l'analyse, modifiables en un seul endroit
  2. Chargement/nettoyage  — lecture du fichier brut, normalisation du texte
  3. Thèmes                — détection des sujets abordés par mots-clés (+ auto-test du lexique)
  4. Indicateurs           — notes, classements, tendances, versions, réponses des éditeurs…
  5. Export                — écriture des fichiers de sortie
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent

# ─────────────────────────────────────────────────────────────────────────────
# 1. PARAMÈTRES
# ─────────────────────────────────────────────────────────────────────────────
CAP_PER_APP = 5000          # plafond de collecte (cf. notebook) : une app à 5 000 avis est « tronquée »
MIN_REVIEWS_RANKING = 100   # en dessous, l'app n'entre pas dans le classement principal
PRIOR_WEIGHT = 50           # note ajustée : chaque app « démarre » avec 50 avis à la note moyenne du secteur
MIN_REVIEWS_WINDOW = 30     # nb d'avis minimum pour publier une note sur une sous-période
TREND_MONTHS = 6            # tendance : 6 derniers mois vs 6 mois précédents
TREND_MIN_CHANGE = 0.05     # en dessous de 0,05 point, un écart est jugé trop petit pour compter
MIN_VERSION_REVIEWS = 40    # une version d'app doit réunir ≥ 40 avis pour être analysée
MIN_NEG_FOR_MATRIX = 50     # une app doit avoir ≥ 50 avis négatifs pour figurer dans la matrice app × thème
QUOTES_MONTHS = 24          # fiche par application : on cite d'abord les avis des 24 derniers mois
SHORT_REVIEW_WORDS = 3      # un avis de ≤ 3 mots (« top », « très bien ») est considéré comme « court »
MONTHLY_SINCE = "2023-01-01"
APP_TRENDS_SINCE = "2024-01-01"

BANKS = {"Ecobank Mobile", "MyBOA", "BIA Niger Mobile", "My KEAZ (Orabank)", "BSIC NET",
         "Atlantique Mobile", "BAGRINET", "BIN MOBILE", "BHN Mobile"}
MOBILE_MONEY = {"My Airtel", "MyMoovNiger", "Wave", "iMoney Finance", "My Nita", "Amanata",
                "Al Izza Business Pay", "AFUWA MONEY", "ZeynaCash", "Coris Money V2", "CCP Mobile"}
RAW_COLUMNS = {"reviewId", "score", "content", "at", "replyContent", "appVersion", "thumbsUpCount",
               "app_id", "app_name"}
CATEGORY = {**dict.fromkeys(BANKS, "Banque"), **dict.fromkeys(MOBILE_MONEY, "Mobile Money")}

# ─────────────────────────────────────────────────────────────────────────────
# LEXIQUE DES THÈMES (utilisé à l'étape 3)
#    Le texte est d'abord mis en minuscules, débarrassé de ses accents
#    (« Mise à jour » → « mise a jour ») et de ses fautes d'apostrophe les plus
#    courantes (« je narrive », « je n arrive » → « je n'arrive »). Chaque
#    expression est ensuite cherchée comme MOT ENTIER : « lent » ne correspond pas
#    à « excellent », ni « cher » à « chercher ».
#    \w*    = « n'importe quelle fin de mot » (connect\w* → connecter, connecte…)
#    (?!…)  = « sauf si c'est suivi de… »    (?<!…) = « sauf si c'est précédé de… »
#    La qualité du classement est mesurée sur les avis annotés à la main de
#    analysis/avis_temoins.csv (voir lexicon_quality).
# ─────────────────────────────────────────────────────────────────────────────
APP = r"(?:l'|cette |votre |mon |ton |son |notre )?(?:appli\w*|app)"
NEG = r"(?:meme |toujours |vraiment |tout simplement |presque )?(?:pas|plus|jamais)"

THEMES: dict[str, list[str]] = {
    "Connexion / Accès": [
        # « connexion internet », « bonne connexion » parlent du réseau, pas du compte
        r"(?<!bonne )(?<!sans )(?<!hors )(?<!pas de )(?<!verifier ma )(?<!verifier votre )conn?e(?:x|ct)ions?"
        r"(?! (?:a )?(?:l')?internet| est (?:bonne|lente|stable|faible))",
        r"(?:de|re)?connect(?:e|er|es|ez|ee|ent|ant)", r"log ?in", r"otp",
        r"mots? de pass\w*", r"password", r"mdp",
        # le « code GAB » sert à retirer de l'argent, il est rangé dans Transactions
        r"(?<!generer un )(?<!genere un )(?<!generer le )(?<!generer des )codes?(?! (?:de retrait|gab|d'erreur|erreur|cvv))",
        r"pin", r"authentifi\w*", r"identifiants?", r"nom d'utilisateur",
        r"(?:utilisateur|client) (?:introuvable|inconnu)", r"questions? (?:secretes?|de securite)",
        r"acced\w*", r"acces+", r"(?:de)?ver+ou?il+\w*", r"(?:de)?bloqu\w*", r"biometri\w*", r"empreintes?",
        r"r?entrer? (?:dans|sur) (?:mon |le |l'|son )?(?:compte|appli\w*|espace)", r"ouvrir mon compte",
        r"chang\w* (?:de |mon |d'|le |votre )?(?:numero de )?(?:telephone|portable|appareil|numero|sim|puce)",
    ],
    "Inscription / Activation": [
        r"inscri\w*", r"enregistr\w*", r"enrol\w*", r"enroul\w*",
        r"cre(?:er|e|ez|ation)\w* (?:\w+ ){0,2}(?:comptes?|profil)", r"ouvr\w* (?:un )?compte",
        # « activer un forfait », « activer ma carte » : autre sujet
        r"(?:re)?activ(?:er|ation|e|ee)(?! (?:\w+ ){0,2}(?:forfaits?|bonus|cartes?|megas?))",
        r"kyc", r"pieces? d'identite", r"cartes? d'identite", r"selfie",
        r"(?:configur\w*|ajout\w*) (?:mon |un |le )?profil",
    ],
    "Bugs / Plantages": [
        r"bug\w*", r"beug\w*", r"bogue\w*", r"crash\w*", r"plant(?:e|er|es|ee|ages?)", r"erreurs?", r"error",
        r"(?:marche|fonctionne|fonctionnent|s'ouvre|s'affiche|demarre) " + NEG,
        r"(?:ca|sa|cela|elle|" + APP + r") (?:ne |n')?(?:repond|passe|charge) " + NEG,
        r"rien (?:ne |n'y |n')?(?:marche|fonctionne|passe)", r"(?:marche|fonctionne) (?:tres )?mal",
        r"(?:pas|plus|non) fonctionnel\w*", r"(?:dys|dis)fonction\w*",
        r"refuse (?:meme |toujours )?(?:de |d')(?:de )?(?:s'ouvrir|ouvrir|fonctionner|marcher|demarrer|passer|charger|se lancer)",
        r"(?:n'arrive|arrive) " + NEG + r" a (?:l'|s')?ouvrir", r"impossible (?:de |d')(?:l'|s')?ouvrir (?:l'|cette )?appli\w*",
        r"(?:se )?ferme (?:toute )?seule?", r"page blanche", r"ecran (?:blanc|noir)", r"pannes?",
        r"maintenance", r"(?:re)?essayer plus tard", r"try again later", r"(?:problemes?|soucis?) techniques?",
        r"instable", r"inutilisable", r"indisponib\w*",
    ],
    "Mise à jour / Installation": [
        r"(?<!jamais )(?<!soldes )mis(?:es?)? a jours?", r"mettre (?:\w+ )?a jour", r"maj", r"update\w*",
        r"(?:nouvel(?:le)?|ancien(?:ne)?|derniere|precedente|autre) (?:version|appli\w*|app)", r"version",
        r"proceed\w*", r"migr(?:er|ation|ate|ite)",
        # « désinstaller » seul exprime la colère, pas un problème d'installation
        r"(?:re)?install\w*", r"(?:re)?telecharg\w*",
    ],
    "Transactions / Argent": [
        r"trans?fer\w*", r"tranf\w*", r"transactions?", r"retraits?", r"retir(?:er|e|es|ee|ez)", r"depots?", r"deposer",
        r"paie\w*", r"payements?", r"payer", r"virements?", r"soldes?", r"argent", r"fonds",
        r"(?<!haut )(?<!bon )(?<!bas )debit\w*", r"rembours\w*", r"credit\w*", r"recharg\w*", r"factur\w*",
        r"operations?", r"plafon\w*", r"deplafon\w*", r"releves?", r"historique", r"salaires?", r"bourses?",
        r"gener\w* (?:un |le |des |mon |de )?codes?", r"codes? (?:de retrait|gab)", r"unites",
    ],
    "Carte bancaire": [
        r"cartes?(?! (?:sim|d'identite|nationale|cni|d'electeur))", r"visa", r"mastercard", r"cvv",
    ],
    "Frais / Tarifs": [
        # « cher » n'est un prix que dans certaines tournures : « Chers développeurs » n'en parle pas
        r"frais", r"tarif\w*", r"commissions?", r"(?:trop|tres|plus|moins|si|aussi|assez|est|sont|coute|coutent|vraiment|pas) cher(?:e|s|es)?",
        r"couts?", r"coute\w*", r"couteu\w*", r"preleve\w*", r"prelevements?", r"(?<!en )payante?s?", r"taxes?", r"ponctions?",
        r"(?<!giga )(?<!go )(?<!gb )(?<!mb )(?<!mo )(?<!forfait )(?<!megas )gratuit\w*",
    ],
    "Service client": [
        r"services? (?:clients?|clientele|apres|support|technique|en ligne|d'aide|d'assistance|depannage)", r"clientele",
        r"support", r"assistance", r"customer (?:service|care)", r"conseill(?:er|ere)s?", r"gestionnaires?",
        r"agences?", r"joindre (?:le|la|les|votre|vos|un|quelqu'un)", r"injoignables?", r"contact(?:er|e|es|ez)", r"reclam\w*",
        r"(?:aucune?|sans|pas de|jamais de|pas eu de) (?:aide|reponses?|suite|retours?|explications?|communication|solutions?)",
        r"personne ne (?:repond|decroche)", r"(?:vous|ils|on|me|m'ont) (?:ne |n'ont |n'avez )?(?:repond\w*|repondu) (?:pas|jamais)",
        r"(?:jamais|pas) repondu", r"decroch\w*", r"(?:je (?:vous |les )?|j'ai )(?:appelle|appele|ecrit|ecris)",
        r"call ?center", r"centre d'appels?", r"hotline", r"numero vert",
    ],
    "Forfaits / Bonus": [
        r"forfaits?", r"bonus", r"roue", r"roulette", r"jet+ons?", r"recompenses?", r"cadeaux?", r"tirages?",
        r"(?![2-5] ?g\b)\d+ ?(?:g|go|gb|gigas?|megas?)", r"gigas?", r"gigabits?", r"megas?", r"netmilay",
    ],
    "Lenteur / Réseau": [
        r"lente?s?", r"lenteurs?", r"lentement", r"slow", r"reseaux?", r"network", r"internet", r"donnees mobiles",
        r"(?:sans|hors|pas de|bonne|mauvaise|verifier ma|verifier votre) connexion", r"connexion est (?:lente|faible)",
        r"chargement", r"charge pas", r"ne charge", r"tourne en rond", r"attente", r"attendre",
        r"trop (?:de temps|long|longue)", r"prend (?:du|beaucoup de|trop de) temps", r"rame", r"timeout", r"delais?",
    ],
    "Sécurité / Fraude": [
        r"(?<!question de )(?<!questions de )(?<!code de )securi\w*", r"arnaqu\w*", r"escro\w*", r"fraud\w*",
        r"vol", r"vole(?:r|e|es|z|nt)?(?! le temps)", r"voleurs?", r"pirat\w*", r"hack\w*", r"disparu\w*", r"disparition",
    ],
    "Facilité / Rapidité": [
        # « tout simplement nul », « pratiquement jamais » ne sont pas des compliments
        r"(?<!pas )(?<!pas tres )facile\w*", r"(?<!pas )simples?", r"simplicite", r"simplifi\w*",
        r"(?<!pas )(?<!peu )(?<!pas tres )pratiques?", r"interface", r"design", r"intuiti\w*",
        r"ergonom\w*", r"rapide\w*", r"rapidite", r"fluide", r"efficace\w*", r"accessible",
    ],
}
POSITIVE_THEMES = {"Facilité / Rapidité"}   # thèmes « compliments » (exclus des irritants)

ENTRY_THEMES = ("Connexion / Accès", "Inscription / Activation", "Mise à jour / Installation")   # « réussir à entrer »

# Phrases témoins : le script s'arrête si le lexique ne les classe pas comme attendu.
# Ajoutez-en une à chaque fois que vous corrigez une erreur de classement.
LEXICON_TESTS = [
    ("Excellent application, je recommande", set(), {"Lenteur / Réseau"}),
    ("L'application est trop lente", {"Lenteur / Réseau"}, set()),
    ("Téléchargement rapide", {"Mise à jour / Installation", "Facilité / Rapidité"}, {"Lenteur / Réseau"}),
    ("Il faut chercher partout, ça ne veut pas marcher", set(), {"Frais / Tarifs"}),
    ("Les frais sont trop chers", {"Frais / Tarifs"}, set()),
    ("Je vous la conseille vivement", set(), {"Service client"}),
    ("Je n'arrive pas à me connecter, le code OTP n'arrive jamais", {"Connexion / Accès"}, set()),
    ("Mon compte est bloqué depuis une semaine", {"Connexion / Accès"}, set()),
    ("Depuis la mise à jour l'application plante", {"Mise à jour / Installation", "Bugs / Plantages"}, set()),
    ("Impossible de créer un compte", {"Inscription / Activation"}, set()),
    ("Il faut insérer la carte SIM", set(), {"Carte bancaire"}),
    ("Impossible de recharger ma carte virtuelle", {"Carte bancaire", "Transactions / Argent"}, set()),
    ("Service client injoignable", {"Service client"}, set()),
    ("On m'a volé mon argent, c'est une arnaque", {"Sécurité / Fraude", "Transactions / Argent"}, set()),
    ("Simple, facile et rapide", {"Facilité / Rapidité"}, set()),
    ("Je narrive pas à rentrer dans mon compte", {"Connexion / Accès"}, set()),
    ("On me dit toujours profil verrouillé", {"Connexion / Accès"}, {"Inscription / Activation"}),
    ("Je n ai pas de connexion internet", {"Lenteur / Réseau"}, {"Connexion / Accès"}),
    ("Impossible de générer un code pour le GAB", {"Transactions / Argent"}, {"Connexion / Accès"}),
    ("L'application refuse de s'ouvrir", {"Bugs / Plantages"}, set()),
    ("Depuis la MAJ rien ne marche", {"Mise à jour / Installation", "Bugs / Plantages"}, set()),
    ("Chers développeurs, revoyez cette application", set(), {"Frais / Tarifs"}),
    ("Je n'ai pas reçu mon bonus de 1Go", {"Forfaits / Bonus"}, set()),
    ("Activer un forfait est impossible", {"Forfaits / Bonus"}, {"Inscription / Activation"}),
    ("Je vous écris mais vous ne répondez jamais", {"Service client"}, {"Bugs / Plantages"}),
    ("C'est tout simplement nul", set(), {"Facilité / Rapidité"}),
]


def normalize(text: str) -> str:
    """minuscules, sans accents, apostrophes unifiées, espaces simples."""
    text = unicodedata.normalize("NFKD", str(text).lower().replace("’", "'"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text).strip()


THEME_RE = {t: re.compile(r"\b(?:" + "|".join(alts) + r")\b") for t, alts in THEMES.items()}


def fix_apostrophes(text: str) -> str:
    """« je narrive », « je n arrive », « l application » → « je n'arrive », « l'application »."""
    text = re.sub(r"\bnarriv", "n'arriv", text)
    return re.sub(r"\b([cdjlmnst]|qu)[ .´`]{1,2}(?=[aeiouh])", r"\1'", text)


def themes_of(text: str) -> set[str]:
    t = fix_apostrophes(normalize(text))
    return {name for name, rx in THEME_RE.items() if rx.search(t)}


def check_lexicon() -> None:
    errors = []
    for sentence, must, must_not in LEXICON_TESTS:
        found = themes_of(sentence)
        if not must <= found or found & must_not:
            errors.append(f"  « {sentence} » → {sorted(found)} (attendu : {sorted(must)}, interdit : {sorted(must_not)})")
    if errors:
        raise SystemExit("Le lexique des thèmes classe mal des phrases témoins :\n" + "\n".join(errors))


# ─────────────────────────────────────────────────────────────────────────────
# Petits outils statistiques
# ─────────────────────────────────────────────────────────────────────────────
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Fourchette à 95 % d'un pourcentage (méthode de Wilson, fiable même avec peu d'avis)."""
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    den = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / den
    return (100 * max(0.0, centre - half), 100 * min(1.0, centre + half))


def mean_diff(before: pd.Series, after: pd.Series, z: float = 1.96) -> tuple[float, float, float]:
    """Écart entre deux notes moyennes (après − avant) et sa marge d'erreur à 95 % (méthode de Welch).

    Si la fourchette contient 0, l'écart peut n'être dû qu'au hasard des avis reçus.
    """
    d = after.mean() - before.mean()
    half = z * math.sqrt(before.var() / len(before) + after.var() / len(after))
    return (d, d - half, d + half)


def r(x, nd: int = 2):
    """Arrondi tolérant aux valeurs manquantes (→ None dans le JSON)."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    return round(float(x), nd)


def pct(mask) -> float:
    return float(mask.mean() * 100) if len(mask) else math.nan


def score_block(g: pd.DataFrame) -> dict:
    """Indicateurs de base pour un groupe d'avis."""
    n = len(g)
    neg = int((g["score"] <= 2).sum())
    lo, hi = wilson(neg, n)
    return {
        "n": n,
        "avg": r(g["score"].mean()),
        "pct_neg": r(100 * neg / n if n else math.nan, 1),
        "neg_lo": r(lo, 1), "neg_hi": r(hi, 1),
        "pct_pos": r(pct(g["score"] >= 4), 1),
    }


def to_json_safe(obj):
    if isinstance(obj, dict):
        return {str(k): to_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_json_safe(v) for v in obj]
    if isinstance(obj, float) and math.isnan(obj):
        return None
    if hasattr(obj, "item"):          # types numpy
        return to_json_safe(obj.item())
    return obj


def lexicon_quality(sample: str = "verification") -> dict:
    """Compare le classement automatique aux avis annotés à la main (analysis/avis_temoins.csv).

    precision : parmi les sujets détectés, % réellement présents dans l'avis.
    recall    : parmi les sujets réellement présents, % détectés.
    Échantillon « reglage » : consulté pendant la mise au point du lexique (score flatteur).
    Échantillon « verification » : tiré et annoté après, c'est lui qui donne la mesure honnête.
    """
    gold = pd.read_csv(ROOT / "analysis/avis_temoins.csv", keep_default_na=False)
    gold = gold[gold["echantillon"] == sample]
    pain = set(THEMES) - POSITIVE_THEMES
    truth = [set(t.split(" + ")) - {""} for t in gold["themes"]]
    found = [themes_of(text) & pain for text in gold["content"]]

    def rates(names: set[str]) -> dict:
        tp = sum(len(t & f & names) for t, f in zip(truth, found))
        n_true, n_found = (sum(len(x & names) for x in xs) for xs in (truth, found))
        return {"n": n_true, "precision": r(100 * tp / n_found, 0) if n_found else None,
                "recall": r(100 * tp / n_true, 0) if n_true else None}

    return {"n_reviews": len(gold), **rates(pain), "by_theme": {t: rates({t}) for t in THEMES if t in pain}}


def main_complaint(neg_app: pd.DataFrame, pain: list[str]) -> dict:
    """Premier motif de plainte d'une app, et les motifs trop proches pour être départagés.

    Deux motifs sont « à égalité » si l'écart entre eux peut venir du hasard (test de McNemar à 95 %).
    """
    shares = neg_app[pain].mean().sort_values(ascending=False, kind="stable")
    top = shares.index[0]
    ties = []
    for other in shares.index[1:]:
        only_top = int((neg_app[top] & ~neg_app[other]).sum())
        only_other = int((neg_app[other] & ~neg_app[top]).sum())
        if (only_top - only_other) ** 2 < 1.96**2 * (only_top + only_other):
            ties.append(other)
    return {"theme": top, "pct": r(100 * shares.iloc[0], 1), "ties": ties}


def reply_core(text: str) -> str:
    """Cœur d'une réponse d'éditeur, sans formule d'appel ni signature (pour repérer les copier-coller)."""
    t = normalize(text).split("^")[0]
    t = re.sub(r"^(?:hello|hi|bonjour|bonsoir|cher|chere|dear)[^,!.]{0,40}[,!.]", "", t)
    t = re.sub(r"[^a-z ]", " ", t)
    return " ".join(t.split()[:12])


# Un avis cité sur le tableau de bord ne doit contenir ni téléphone, ni n° de compte, ni e-mail, ni lien
CONTACT_RE = re.compile(r"(?:\d[ .-]?){8,}|\S+@\S+|https?://|www\.")


def quote(x) -> dict:
    """Un avis prêt à être cité (sans nom d'auteur, coupé à 320 caractères)."""
    txt = re.sub(r"\s+", " ", str(x["content"])).strip()
    txt = txt if len(txt) <= 320 else txt[:317].rsplit(" ", 1)[0] + "…"
    return {"app": x["app_name"], "score": int(x["score"]), "date": str(x["at"].date()),
            "thumbs": int(x["thumbsUpCount"]), "text": txt}


def load_raw(path: Path) -> pd.DataFrame:
    """Lit les avis bruts et s'arrête avec un message clair si le fichier n'est pas exploitable."""
    if not path.exists():
        raise SystemExit(f"Fichier introuvable : {path}\nLancez d'abord notebooks/scrape_playstore_reviews.ipynb.")
    # Seule une case vide est « manquante » : un avis qui dit « null » ou « NA » est un vrai avis.
    raw = pd.read_csv(path, keep_default_na=False, na_values=[""], dtype={"appVersion": "str"})
    missing = RAW_COLUMNS - set(raw.columns)
    if missing:
        raise SystemExit(f"Colonnes absentes de {path.name} : {', '.join(sorted(missing))}")
    unknown = set(raw["app_name"]) - set(CATEGORY)
    if unknown:
        raise SystemExit(f"Applications sans catégorie : {', '.join(sorted(map(str, unknown)))}\n"
                         "Ajoutez-les à BANKS ou à MOBILE_MONEY dans la section « 1. PARAMÈTRES ».")
    return raw


def main() -> None:
    check_lexicon()

    # ─────────────────────────────────────────────────────────────────────────
    # 2. CHARGEMENT & NETTOYAGE
    # ─────────────────────────────────────────────────────────────────────────
    raw = load_raw(ROOT / "data/all_playstore_reviews.csv")
    n_raw = len(raw)
    n_collected = raw.groupby("app_name").size()     # avant nettoyage : sert à repérer les apps plafonnées
    dup_ids = int(raw["reviewId"].duplicated().sum())
    df = raw.drop_duplicates("reviewId").dropna(subset=["content"]).copy()
    df["at"] = pd.to_datetime(df["at"], errors="coerce")
    df = df.dropna(subset=["at"])
    df["month"] = df["at"].dt.to_period("M").astype(str)
    df["category"] = df["app_name"].map(CATEGORY)
    df["n_words"] = df["content"].map(lambda s: len(normalize(s).split()))
    df["is_short"] = df["n_words"] <= SHORT_REVIEW_WORDS
    df["has_reply"] = df["replyContent"].notna()
    df["sentiment"] = pd.cut(df["score"], [0, 2, 3, 5], labels=["Négatif", "Neutre", "Positif"])
    df["is_neg"] = df["score"] <= 2

    # ─────────────────────────────────────────────────────────────────────────
    # 3. THÈMES
    # ─────────────────────────────────────────────────────────────────────────
    found = df["content"].map(themes_of)
    for t in THEMES:
        df[t] = found.map(lambda s, t=t: t in s)
    df["n_themes"] = found.map(len)
    pain = [t for t in THEMES if t not in POSITIVE_THEMES]
    df["any_pain"] = df[pain].any(axis=1)

    out_cols = ["reviewId", "score", "content", "at", "replyContent", "appVersion",
                "thumbsUpCount", "app_id", "app_name", "month", "category", "n_words", "is_short",
                "has_reply", "sentiment", *THEMES, "n_themes"]
    df[out_cols].to_csv(ROOT / "data/reviews_clean.csv", index=False, encoding="utf-8-sig")

    neg = df[df["is_neg"]]
    end = df["at"].max()
    start = df["at"].min()

    # ─────────────────────────────────────────────────────────────────────────
    # 4. INDICATEURS
    # ─────────────────────────────────────────────────────────────────────────
    agg: dict = {}

    # 4.a Couverture : quelles périodes sont réellement comparables ?
    cov = df.groupby("app_name").agg(n=("reviewId", "size"), first=("at", "min"), last=("at", "max"))
    cov["capped"] = n_collected >= CAP_PER_APP
    # Pour une app tronquée, on n'a que ses 5 000 avis les plus récents : sa période couverte
    # commence à son 1er avis collecté. La « fenêtre commune » commence quand TOUTES les apps
    # tronquées sont couvertes — à l'intérieur, toutes les apps sont comparées sur la même période.
    window_start = cov.loc[cov["capped"], "first"].max() if cov["capped"].any() else start
    in_window = df["at"] >= window_start
    trend_mid = end - pd.DateOffset(months=TREND_MONTHS)
    trend_start = end - pd.DateOffset(months=2 * TREND_MONTHS)

    # 4.b Réponses des éditeurs : part de réponses « modèles » (même texte ≥ 3 fois)
    rep = df[df["has_reply"]].copy()
    rep["core"] = rep["replyContent"].map(reply_core)
    rep["templated"] = rep.groupby(["app_name", "core"])["core"].transform("size") >= 3
    templated_by_app = rep.groupby("app_name")["templated"].agg(["size", "mean"])

    # 4.c KPI globaux
    m_global = df["score"].mean()
    agg["kpis"] = {
        "total_reviews": len(df),
        "n_apps": int(df["app_name"].nunique()),
        "avg_score": r(m_global),
        "pct_negative": r(pct(df["is_neg"]), 1),
        "pct_positive": r(pct(df["score"] >= 4), 1),
        "reply_rate": r(pct(df["has_reply"]), 1),
        "reply_rate_neg": r(pct(neg["has_reply"]), 1),
        "templated_reply_share": r(100 * rep["templated"].mean(), 1),
        "pct_short": r(pct(df["is_short"]), 1),
        "neg_with_theme": r(pct(neg["any_pain"]), 1),
        "neg_with_theme_long": r(pct(neg.loc[~neg["is_short"], "any_pain"]), 1),
        "neg_with_theme_bk": r(pct(neg.loc[neg["category"] == "Banque", "any_pain"]), 1),
        "neg_with_theme_mm": r(pct(neg.loc[neg["category"] == "Mobile Money", "any_pain"]), 1),
        "neg_entry_bk": r(pct(neg.loc[neg["category"] == "Banque", list(ENTRY_THEMES)].any(axis=1)), 1),
        "period": f"{start.date()} → {end.date()}",
        "period_start": str(start.date()), "period_end": str(end.date()),
    }
    agg["data_quality"] = {
        "raw_rows": n_raw,
        "duplicate_ids_removed": dup_ids,
        "empty_or_undated_removed": int(n_raw - dup_ids - len(df)),
        "pct_without_version": r(pct(df["appVersion"].isna()), 1),
        "capped_apps": sorted(cov.index[cov["capped"]].tolist()),
    }
    agg["params"] = {
        "cap_per_app": CAP_PER_APP, "min_reviews_ranking": MIN_REVIEWS_RANKING,
        "prior_weight": PRIOR_WEIGHT, "min_reviews_window": MIN_REVIEWS_WINDOW,
        "trend_months": TREND_MONTHS, "trend_min_change": TREND_MIN_CHANGE,
        "min_version_reviews": MIN_VERSION_REVIEWS, "short_review_words": SHORT_REVIEW_WORDS,
        "min_neg_for_matrix": MIN_NEG_FOR_MATRIX,
    }
    agg["windows"] = {
        "common_start": str(window_start.date()), "common_end": str(end.date()),
        "trend_prev": f"{trend_start.date()} → {trend_mid.date()}",
        "trend_recent": f"{trend_mid.date()} → {end.date()}",
    }

    # 4.d Par application
    rows = []
    for app, g in df.groupby("app_name"):
        c = cov.loc[app]
        b = score_block(g)
        gn = g[g["is_neg"]]
        # note ajustée (moyenne « bayésienne ») : protège contre les apps à 5 avis notées 5/5
        adj = (g["score"].sum() + PRIOR_WEIGHT * m_global) / (len(g) + PRIOR_WEIGHT)
        w = g[g["at"] >= window_start]
        prev = g[(g["at"] > trend_start) & (g["at"] <= trend_mid)]
        recent = g[g["at"] > trend_mid]
        prev_complete = (not c["capped"]) or c["first"] <= trend_start
        trend_ok = prev_complete and len(prev) >= MIN_REVIEWS_WINDOW and len(recent) >= MIN_REVIEWS_WINDOW
        d, d_lo, d_hi = mean_diff(prev["score"], recent["score"]) if trend_ok else (None, None, None)
        top_pain = main_complaint(gn, pain) if len(gn) >= 20 else None
        tpl = templated_by_app["mean"].get(app) if templated_by_app["size"].get(app, 0) >= 20 else None
        rows.append({
            "app_name": app, "cat": g["category"].iloc[0], "reviews": b["n"],
            "avg": b["avg"], "adj": r(adj), "pct_neg": b["pct_neg"],
            "neg_lo": b["neg_lo"], "neg_hi": b["neg_hi"], "pct_pos": b["pct_pos"],
            "reply": r(pct(g["has_reply"]), 1), "reply_neg": r(pct(gn["has_reply"]), 1) if len(gn) else None,
            "templated": r(100 * tpl, 1) if tpl is not None else None,
            "first": str(c["first"].date()), "last": str(c["last"].date()), "capped": bool(c["capped"]),
            "window_n": len(w), "window_avg": r(w["score"].mean()) if len(w) >= MIN_REVIEWS_WINDOW else None,
            "window_pct_neg": r(pct(w["is_neg"]), 1) if len(w) >= MIN_REVIEWS_WINDOW else None,
            "prev_avg": r(prev["score"].mean()) if trend_ok else None,
            "recent_avg": r(recent["score"].mean()) if trend_ok else None,
            "trend": r(d), "trend_lo": r(d_lo), "trend_hi": r(d_hi),
            # hausse ou baisse « nette » : la marge d'erreur exclut 0 ET l'écart est assez grand pour compter
            "trend_clear": bool((d_lo > 0 or d_hi < 0) and abs(d) >= TREND_MIN_CHANGE) if trend_ok else None,
            "n_neg": len(gn), "top_pain": top_pain,
            "ranked": b["n"] >= MIN_REVIEWS_RANKING,
        })
    agg["by_app"] = sorted(rows, key=lambda x: -x["reviews"])

    # 4.e Par catégorie : moyenne pondérée par les avis, moyenne simple des apps, fenêtre commune
    cats = []
    for cat, g in df.groupby("category"):
        apps = [a for a in rows if a["cat"] == cat and a["ranked"]]
        w = g[g["at"] >= window_start]
        cats.append({
            "category": cat, **score_block(g),
            "n_apps": int(g["app_name"].nunique()),
            "avg_of_apps": r(sum(a["avg"] for a in apps) / len(apps)) if apps else None,
            "window": score_block(w),
        })
    agg["by_category"] = cats

    # 4.f Distribution des notes (global et par catégorie, en %)
    agg["score_dist"] = {int(k): int(v) for k, v in df["score"].value_counts().sort_index().items()}
    agg["score_dist_by_category"] = {
        cat: {int(k): r(100 * v, 1) for k, v in g["score"].value_counts(normalize=True).sort_index().items()}
        for cat, g in df.groupby("category")
    }

    # 4.g Évolution mensuelle (global + par catégorie) et des principales apps
    mo = df[df["at"] >= MONTHLY_SINCE]
    monthly = mo.groupby("month").agg(n=("score", "size"), avg=("score", "mean"))
    by_cat = mo.groupby(["month", "category"])["score"].agg(["size", "mean"])
    n_cat = by_cat["size"].unstack(fill_value=0).reindex(columns=["Banque", "Mobile Money"], fill_value=0)
    avg_cat = by_cat["mean"].unstack().reindex(columns=["Banque", "Mobile Money"])   # NaN = aucun avis ce mois-là
    agg["monthly"] = [
        {"month": m, "n": int(row["n"]), "avg": r(row["avg"]),
         "n_bk": int(n_cat.loc[m, "Banque"]), "n_mm": int(n_cat.loc[m, "Mobile Money"]),
         "avg_bk": r(avg_cat.loc[m, "Banque"]), "avg_mm": r(avg_cat.loc[m, "Mobile Money"])}
        for m, row in monthly.iterrows()
    ]
    agg["sample_entries"] = [
        {"app": a, "first": str(cov.loc[a, "first"].date()), "month": str(cov.loc[a, "first"].to_period("M"))}
        for a in cov.index[cov["capped"]] if cov.loc[a, "first"] >= pd.Timestamp(MONTHLY_SINCE)
    ]
    top6 = [a["app_name"] for a in agg["by_app"][:6]]
    ma = (df[(df["at"] >= APP_TRENDS_SINCE) & df["app_name"].isin(top6)]
          .groupby(["month", "app_name"])["score"].agg(["size", "mean"]))
    ma = ma[ma["size"] >= 10]["mean"].round(2).unstack().reset_index()
    agg["monthly_by_app"] = json.loads(ma.to_json(orient="records"))

    # 4.h Thèmes : fréquence, gravité, poids dans les plaintes, votes « utile »
    themes = []
    for t in THEMES:
        s = df[t]
        sn = neg[t]
        themes.append({
            "theme": t, "positive": t in POSITIVE_THEMES,
            "n": int(s.sum()),
            "avg": r(df.loc[s, "score"].mean()),
            "pct_neg": r(pct(df.loc[s, "is_neg"]), 1),
            "share_of_neg": r(pct(sn), 1),                                   # % des avis négatifs qui citent le thème
            "share_of_neg_bk": r(pct(neg.loc[neg["category"] == "Banque", t]), 1),
            "share_of_neg_mm": r(pct(neg.loc[neg["category"] == "Mobile Money", t]), 1),
            "thumbs_neg": int(neg.loc[sn, "thumbsUpCount"].sum()),            # nb de « utile » sur ces plaintes
        })
    themes.sort(key=lambda x: (x["positive"], -x["share_of_neg"]))
    agg["themes"] = themes
    agg["lexicon_quality"] = lexicon_quality()

    # 4.i Matrice app × thème : % des avis négatifs de chaque app qui citent chaque thème
    matrix = []
    for app, g in neg.groupby("app_name"):
        if len(g) >= MIN_NEG_FOR_MATRIX:
            matrix.append({"app": app, "n_neg": len(g), "cat": g["category"].iloc[0],
                           "values": {t: r(100 * g[t].mean(), 1) for t in pain}})
    agg["theme_matrix"] = sorted(matrix, key=lambda x: -x["n_neg"])

    # 4.j Versions : quelles mises à jour ont fait monter ou chuter la satisfaction ?
    versions = {}
    for app, g in df.dropna(subset=["appVersion"]).groupby("app_name"):
        if len(g) < 300:
            continue
        v = (g.groupby("appVersion")
             .agg(n=("score", "size"), avg=("score", "mean"), neg=("is_neg", "mean"),
                  n_neg=("is_neg", "sum"), n_pos=("score", lambda x: int((x >= 4).sum())), first=("at", "min"))
             .query("n >= @MIN_VERSION_REVIEWS").sort_values("first"))
        if len(v) >= 3:
            versions[app] = [{"version": str(k), "first": str(x["first"].date()), "n": int(x["n"]),
                              "avg": r(x["avg"]), "pct_neg": r(100 * x["neg"], 1),
                              "n_neg": int(x["n_neg"]), "n_pos": int(x["n_pos"])} for k, x in v.iterrows()]
    agg["versions"] = versions

    # 4.k Réponses des éditeurs
    agg["replies"] = {
        "by_score": {int(k): r(100 * v, 1) for k, v in df.groupby("score")["has_reply"].mean().items()},
    }

    # 4.l Verbatims : les plaintes les plus « approuvées » (votes utile) par thème, sans nom d'auteur.
    #     On privilégie les avis centrés sur 1 ou 2 thèmes (plus représentatifs du thème illustré).
    used: set[str] = set()
    verb = {}
    pool = df[(df["n_words"] >= 12) & ~df["content"].str.contains(CONTACT_RE)]
    pool = pool.assign(focused=lambda d: d["n_themes"] <= 2)
    pool = pool.sort_values(["focused", "thumbsUpCount", "at"], ascending=False)
    for t in THEMES:
        sel = pool[pool[t] & (pool["score"] >= 4 if t in POSITIVE_THEMES else pool["is_neg"])]
        picks = []
        for _, x in sel.iterrows():
            q = quote(x)
            # l'extrait affiché doit lui-même parler du sujet (pas seulement la partie coupée)
            if x["reviewId"] in used or t not in themes_of(q["text"]):
                continue
            used.add(x["reviewId"])
            picks.append(q)
            if len(picks) == 3:
                break
        verb[t] = picks
    agg["verbatims"] = verb

    # 4.m Fiche par application : ce qu'on lui reproche, ce qui plaît. Avis récents en priorité,
    #     sinon les plus votés datent souvent de 2019-2020 et décrivent une appli qui n'existe plus.
    recent_from = end - pd.DateOffset(months=QUOTES_MONTHS)
    by_votes = (pool.assign(fresh=pool["at"] > recent_from)
                .sort_values(["fresh", "thumbsUpCount", "at"], ascending=False))
    agg["app_quotes"] = {
        app: {"neg": [quote(x) for _, x in g[g["is_neg"] & g["any_pain"]].head(3).iterrows()],
              "pos": [quote(x) for _, x in g[g["score"] >= 4].head(2).iterrows()]}
        for app, g in by_votes.groupby("app_name")
    }

    # ─────────────────────────────────────────────────────────────────────────
    # 5. EXPORT
    # ─────────────────────────────────────────────────────────────────────────
    agg = to_json_safe(agg)
    (ROOT / "analysis/aggregates.json").write_text(json.dumps(agg, ensure_ascii=False, indent=1), encoding="utf-8")
    (ROOT / "docs/data.js").write_text(
        "// Fichier généré automatiquement par analysis/analyze_reviews.py — ne pas modifier à la main.\n"
        "window.D = " + json.dumps(agg, ensure_ascii=False) + ";\n", encoding="utf-8")

    k = agg["kpis"]
    print(f"✔ {k['total_reviews']:,} avis · {k['n_apps']} apps · note moyenne {k['avg_score']} · "
          f"{k['pct_negative']} % négatifs".replace(",", " "))
    print(f"✔ Fenêtre commune de comparaison : {agg['windows']['common_start']} → {agg['windows']['common_end']}")
    q = agg["lexicon_quality"]
    print(f"✔ Classement par sujet, mesuré sur {q['n_reviews']} avis annotés : "
          f"précision {q['precision']:.0f} %, rappel {q['recall']:.0f} %")
    print("✔ Fichiers écrits : data/reviews_clean.csv · analysis/aggregates.json · docs/data.js")


if __name__ == "__main__":
    main()
