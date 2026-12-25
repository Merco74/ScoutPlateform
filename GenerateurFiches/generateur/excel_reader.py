"""Lecture du fichier Excel des réponses et construction des données de chaque inscrit."""

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import openpyxl

from . import formats
from .mapping import Mapping


class ExcelFormatError(Exception):
    """Le fichier Excel ne correspond pas au formulaire attendu."""


@dataclass
class Inscrit:
    row: int
    branch: str
    section: str
    nom: str
    horodateur: datetime | None
    values: dict[str, str] = field(default_factory=dict)        # placeholder -> texte
    checks: dict[str, bool | None] = field(default_factory=dict)  # champ -> case cochée ?
    rappels: dict[str, str] = field(default_factory=dict)       # vaccin -> date de rappel
    warnings: list[str] = field(default_factory=list)


@dataclass
class Ignored:
    row: int
    nom: str
    section: str
    reason: str


@dataclass
class ReadResult:
    inscrits: list[Inscrit] = field(default_factory=list)
    ignored: list[Ignored] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


_SCHOOL_YEAR_RE = re.compile(r"\b20\d\d\s*/\s*(?:20)?\d\d\b")


def normalize_header(text) -> str:
    text = " ".join(str(text).replace("’", "'").split())
    return _SCHOOL_YEAR_RE.sub("<annee>", text)


class HeaderIndex:
    """Recherche de colonnes par en-tête (exact, sinon préfixe unique)."""

    def __init__(self, headers):
        self._headers = [normalize_header(h) if h is not None else "" for h in headers]
        self.missing: list[str] = []

    def find(self, wanted: str) -> int | None:
        target = normalize_header(wanted)
        exact = [i for i, h in enumerate(self._headers) if h == target]
        candidates = exact or [i for i, h in enumerate(self._headers) if h.startswith(target)]
        if len(candidates) == 1:
            return candidates[0]
        self.missing.append(f"« {wanted} »" + (" (ambigu)" if candidates else ""))
        return None


@dataclass
class Columns:
    common: dict[str, int | None]
    camp: dict[str, list[int | None]]
    branches: dict[str, dict[str, int | None]]


def _resolve_columns(index: HeaderIndex, config: Mapping) -> Columns:
    columns = Columns(
        common={k: index.find(h) for k, h in config.common_headers.items()},
        camp={k: [index.find(h) for h in hs] for k, hs in config.camp_headers.items()},
        branches={
            name: {k: (index.find(h) if h else None) for k, h in branch.columns.items()}
            for name, branch in config.branches.items()
        },
    )
    if index.missing:
        raise ExcelFormatError(
            "Le fichier Excel ne correspond pas au formulaire attendu. Colonnes introuvables :\n- "
            + "\n- ".join(index.missing)
            + "\n\nVérifiez le fichier choisi ou adaptez mapping.json."
        )
    return columns


def _cell(row: tuple, index: int | None):
    if index is None or index >= len(row):
        return None
    value = row[index]
    return None if isinstance(value, str) and not value.strip() else value


def _first(row: tuple, indexes: list[int | None]):
    return next((v for v in (_cell(row, i) for i in indexes) if v is not None), None)


def _classify(row: tuple, cols: Columns, config: Mapping) -> str:
    choice = formats.norm(_cell(row, cols.common["branche"]))
    keywords = config.classification
    if keywords["louveteaux"] in choice:
        return "louveteaux"
    if keywords["absent_au_camp"] in choice:
        majeur = formats.norm(_cell(row, cols.common["majeur_absent"]))
        return "absent_majeur" if keywords["majeur"] in majeur else "absent_mineur"
    if keywords["present_au_camp"] in choice:
        return "camp"
    return ""


def _build_inscrit(row_num: int, row: tuple, branch: str, cols: Columns, config: Mapping) -> Inscrit:
    c = cols.branches[branch]
    settings = config.branches[branch]

    def get(key):
        return _cell(row, c.get(key))

    nom = formats.format_name(get("nom"))
    if not nom:
        raise ValueError("nom et prénom de l'inscrit non renseigné")
    section = settings.section or formats.format_name(get("troupe")) or config.default_section
    horodateur = _cell(row, cols.common["horodateur"])
    horodateur = horodateur if isinstance(horodateur, datetime) else None
    inscrit = Inscrit(row=row_num, branch=branch, section=section, nom=nom, horodateur=horodateur)

    adresse = formats.to_text(get("adresse"))
    urgence1 = formats.format_name(get("urgence1_nom"))
    taille, poids, complete = formats.parse_taille_poids(get("taille_poids"))
    if not complete:
        inscrit.warnings.append("taille/poids pas entièrement interprétés, à vérifier")
    medecin_nom, medecin_tel = formats.split_medecin(get("medecin"))
    email = next((formats.to_text(v) for v in (get("email_inscrit"), get("email_responsable"),
                                                _cell(row, cols.common["email_formulaire"])) if v), "")

    inscrit.values = {
        "NOM_PRENOM": nom,
        "DATE_NAISSANCE": formats.format_date(get("date_naissance")),
        "ADRESSE_POSTALE": adresse,
        "ADRESSE_EMAIL": email,
        "TELEPHONE": formats.format_phone(get("telephone")),
        "NOM_PRENOM_URGENCE": urgence1,
        "TEL_URGENCE": formats.format_phone(get("urgence1_tel")),
        "NOM_PRENOM_URGENCE_2": formats.format_name(get("urgence2_nom")),
        "TEL_URGENCE_2": formats.format_phone(get("urgence2_tel")),
        "AUTRE_CLUB": formats.to_text(get("club")),
        "TAILLE": taille,
        "POIDS": poids,
        "PRECISION_ALLERGIE": formats.to_text(get("allergie_precision")),
        "DIFFICULTE_SANTE": formats.to_text(get("difficultes_sante")),
        "ELEMENTS_PORTES": formats.to_text(get("elements_portes")),
        "COMPORTEMENT": formats.to_text(get("comportement")),
        "NOM_PRENOM_MEDECIN": medecin_nom,
        "TEL_MEDECIN": medecin_tel,
        "NUM_SECU": formats.format_nir(get("num_secu")),
        "NOM_PRENOM_SOUSSIGNE": urgence1 if settings.minor else "",
        "VILLE": formats.extract_ville(adresse),
        "DATE_JOUR": formats.format_long_date(horodateur) if horodateur else "",
        "SIGNATURE": "",
    }

    checks: dict[str, bool | None] = {}
    for group, keywords in config.choice_keywords.items():
        checks.update(formats.choices_to_flags(get(group), keywords))
    checks["autre_club"] = bool(inscrit.values["AUTRE_CLUB"])
    checks["traitement"] = formats.yes_no(get("traitement"))
    checks["sexe"] = None                    # absent du formulaire
    checks["auth_hospitalisation"] = False   # absent du formulaire : à cocher par le signataire
    checks["auth_intervention"] = False
    checks["auth_image"] = formats.yes_no(get("droit_image")) is True
    checks["auth_transport"] = formats.yes_no(get("transport")) is True
    inscrit.checks = checks

    checked_recommended = [f for f in config.recommended_order if checks.get(f)]
    inscrit.rappels = {"obligatoires": formats.format_rappel(get("rappel_obligatoires"))}
    inscrit.rappels.update(formats.split_rappels_recommandes(
        get("rappel_recommandes"), checked_recommended, config.recommended_date_patterns,
        config.recommended_other))
    return inscrit


def _deduplicate(result: ReadResult) -> None:
    """Même personne inscrite plusieurs fois : on garde la réponse la plus récente."""
    latest: dict[tuple[str, str], Inscrit] = {}
    for inscrit in result.inscrits:
        key = (inscrit.section, formats.norm(inscrit.nom))
        kept = latest.get(key)
        if kept is None:
            latest[key] = inscrit
            continue
        newer, older = sorted((kept, inscrit), key=lambda i: (i.horodateur or datetime.min, i.row),
                              reverse=True)
        latest[key] = newer
        result.warnings.append(f"Ligne {older.row} ignorée : doublon de {older.nom} "
                               f"(réponse plus récente de la ligne {newer.row} conservée)")
    result.inscrits = sorted(latest.values(), key=lambda i: (i.section, formats.norm(i.nom)))


def read_inscriptions(path: Path, config: Mapping) -> ReadResult:
    try:
        workbook = openpyxl.load_workbook(path, data_only=True, read_only=True)
    except Exception as exc:
        raise ExcelFormatError(f"Impossible d'ouvrir le fichier Excel : {exc}") from exc
    result = ReadResult()
    try:
        rows = workbook.worksheets[0].iter_rows(values_only=True)
        headers = next(rows, None)
        if not headers:
            raise ExcelFormatError("Le fichier Excel est vide.")
        cols = _resolve_columns(HeaderIndex(headers), config)
        for row_num, row in enumerate(rows, start=2):
            if all(_cell(row, i) is None for i in range(len(row))):
                continue
            try:
                branch = _classify(row, cols, config)
                if branch == "camp":
                    nom = formats.format_name(_first(row, cols.camp["nom"])) or "(nom non renseigné)"
                    troupe = formats.format_name(_first(row, cols.camp["troupe"]))
                    result.ignored.append(Ignored(row_num, nom, troupe,
                                                  "présent au camp d'été : données absentes de ce formulaire"))
                elif branch:
                    result.inscrits.append(_build_inscrit(row_num, row, branch, cols, config))
                else:
                    result.errors.append(f"Ligne {row_num} : type d'inscription non reconnu")
            except Exception as exc:
                result.errors.append(f"Ligne {row_num} : {exc}")
    finally:
        workbook.close()
    _deduplicate(result)
    return result
