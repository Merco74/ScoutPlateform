"""Chargement et validation de la configuration `mapping.json`.

`mapping.json` décrit les colonnes Excel de chaque parcours du formulaire, les mots-clés des
réponses à choix multiples et les règles d'interprétation des templates. Il se trouve à côté de
l'exe (à la racine du projet en développement) et se modifie sans recompiler. S'il manque à côté
de l'exe, la configuration par défaut embarquée dans l'exe y est recopiée.
"""

import json
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from .formats import norm

MAPPING_FILENAME = "mapping.json"

# Identifiants attendus par le programme (les valeurs associées sont libres dans le JSON)
COMMON_KEYS = ("horodateur", "email_formulaire", "branche", "majeur_absent")
CLASSIFICATION_KEYS = ("louveteaux", "absent_au_camp", "present_au_camp", "majeur")
CAMP_KEYS = ("nom", "troupe")
BRANCH_NAMES = ("louveteaux", "absent_mineur", "absent_majeur")
COLUMN_KEYS = (
    "troupe", "email_responsable", "email_inscrit", "nom", "date_naissance", "adresse", "telephone",
    "club", "urgence1_nom", "urgence1_tel", "urgence2_nom", "urgence2_tel", "vaccins_obligatoires",
    "rappel_obligatoires", "vaccins_recommandes", "rappel_recommandes", "taille_poids", "traitement",
    "maladies", "allergies", "allergie_precision", "difficultes_sante", "elements_portes",
    "comportement", "medecin", "num_secu", "droit_image", "transport",
)
# Champs booléens calculés par le programme, en plus de ceux de « choix_multiples »
COMPUTED_FIELDS = ("autre_club", "traitement", "sexe", "auth_hospitalisation", "auth_intervention",
                   "auth_image", "auth_transport")


class MappingError(Exception):
    """mapping.json absent, illisible ou incohérent."""


@dataclass(frozen=True)
class Branch:
    section: str | None           # None : section lue dans la colonne « troupe »
    minor: bool
    columns: dict[str, str | None]  # champ logique -> en-tête Excel (None = absent)


@dataclass(frozen=True)
class Mapping:
    common_headers: dict[str, str]
    classification: dict[str, str]
    camp_headers: dict[str, list[str]]
    branches: dict[str, Branch]
    default_section: str
    choice_keywords: dict[str, dict[str, list[str]]]
    recommended_order: list[str]
    recommended_other: str
    recommended_date_patterns: dict[str, re.Pattern]
    template_prefix: str
    section_markers: list[tuple[str, re.Pattern]]
    checkbox_rules: list[tuple[str, str, str]]   # (section, début du libellé, champ)
    two_option_rules: list[tuple[str, str]]      # (mot-clé de la question, champ)
    option_labels: dict[str, str]
    obligatory_date_sections: frozenset[str]
    contextual_placeholders: dict[str, list[tuple[str, str]]]
    checked_box: str
    unchecked_box: str
    box_fallback_font: str


# ----------------------------------------------------------------------------------------
# Emplacement du fichier
# ----------------------------------------------------------------------------------------
def bundled_default_path() -> Path:
    """mapping.json par défaut : embarqué dans l'exe, ou à la racine du projet."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / MAPPING_FILENAME
    return Path(__file__).resolve().parent.parent / MAPPING_FILENAME


def ensure_mapping_file(base_dir: Path) -> tuple[Path, bool]:
    """Retourne (chemin de mapping.json, True s'il vient d'être créé depuis la version par défaut)."""
    path = base_dir / MAPPING_FILENAME
    if path.is_file():
        return path, False
    default = bundled_default_path()
    if not default.is_file() or default.resolve() == path.resolve():
        raise MappingError(f"Fichier de configuration introuvable :\n{path}")
    try:
        shutil.copyfile(default, path)
    except OSError as exc:
        raise MappingError(f"Impossible de créer {path} : {exc}") from exc
    return path, True


# ----------------------------------------------------------------------------------------
# Lecture et validation
# ----------------------------------------------------------------------------------------
_KIND_NAMES = {str: "un texte", bool: "true ou false", dict: "un objet { }", list: "une liste [ ]"}


class _Parser:
    """Lecture tolérante : accumule toutes les erreurs pour les signaler en une fois."""

    def __init__(self):
        self.errors: list[str] = []

    def get(self, data, key: str, kind: type, where: str = "", nullable: bool = False):
        label = f"{where}.{key}" if where else key
        if not isinstance(data, dict) or key not in data:
            self.errors.append(f"« {label} » manquant")
            return None
        value = data[key]
        if value is None and nullable:
            return None
        if not isinstance(value, kind):
            self.errors.append(f"« {label} » doit être {_KIND_NAMES[kind]}{' ou null' if nullable else ''}")
            return None
        return value

    def texts(self, data, key: str, where: str) -> list[str]:
        values = self.get(data, key, list, where) or []
        if not all(isinstance(v, str) for v in values):
            self.errors.append(f"« {where}.{key} » doit être une liste de textes")
            return []
        return values

    def records(self, data, key: str, where: str, fields: tuple[str, ...]) -> list[tuple[str, ...]]:
        """Liste d'objets dont les `fields` sont des textes -> liste de tuples."""
        result = []
        for i, item in enumerate(self.get(data, key, list, where) or [], start=1):
            values = tuple(self.get(item, f, str, f"{where}.{key}[{i}]") for f in fields)
            if None not in values:
                result.append(values)
        return result

    def regex(self, pattern, label: str) -> re.Pattern | None:
        try:
            return re.compile(pattern)
        except (re.error, TypeError) as exc:
            self.errors.append(f"« {label} » : expression régulière invalide ({exc})")
            return None

    def check_known(self, value: str, known, label: str, what: str) -> None:
        if value not in known:
            self.errors.append(f"« {label} » : {what} « {value} » inconnu(e) "
                               f"(attendu : {', '.join(sorted(known))})")


def _parse(raw) -> Mapping:
    if not isinstance(raw, dict):
        raise MappingError(f"{MAPPING_FILENAME} doit contenir un objet {{ … }}")
    p = _Parser()

    common = p.get(raw, "colonnes_communes", dict) or {}
    classification = p.get(raw, "classification", dict) or {}
    camp = p.get(raw, "colonnes_camp", dict) or {}
    parcours = p.get(raw, "parcours", dict) or {}

    branches = {}
    for name in BRANCH_NAMES:
        where = f"parcours.{name}"
        data = p.get(parcours, name, dict, "parcours") or {}
        columns = p.get(data, "colonnes", dict, where) or {}
        branches[name] = Branch(
            section=p.get(data, "section", str, where, nullable=True),
            minor=bool(p.get(data, "mineur", bool, where)),
            columns={k: p.get(columns, k, str, f"{where}.colonnes", nullable=True) for k in COLUMN_KEYS},
        )

    choice_keywords: dict[str, dict[str, list[str]]] = {}
    for group, fields in (p.get(raw, "choix_multiples", dict) or {}).items():
        if group.startswith("_"):
            continue
        p.check_known(group, COLUMN_KEYS, f"choix_multiples.{group}", "colonne")
        if isinstance(fields, dict):
            choice_keywords[group] = {
                field: [norm(k) for k in p.texts(fields, field, f"choix_multiples.{group}")]
                for field in fields if not field.startswith("_")}
        else:
            p.errors.append(f"« choix_multiples.{group} » doit être {_KIND_NAMES[dict]}")
    known_fields = {f for fields in choice_keywords.values() for f in fields} | set(COMPUTED_FIELDS)

    recommended = p.get(raw, "vaccins_recommandes", dict) or {}
    recommended_fields = set(choice_keywords.get("vaccins_recommandes", {}))
    order = p.texts(recommended, "ordre", "vaccins_recommandes")
    other = p.get(recommended, "champ_autres", str, "vaccins_recommandes") or ""
    raw_patterns = p.get(recommended, "motifs_dates", dict, "vaccins_recommandes") or {}
    for field in order:
        p.check_known(field, recommended_fields, "vaccins_recommandes.ordre", "champ")
    if other:
        p.check_known(other, recommended_fields, "vaccins_recommandes.champ_autres", "champ")
    date_patterns = {}
    for field, pattern in raw_patterns.items():
        label = f"vaccins_recommandes.motifs_dates.{field}"
        p.check_known(field, recommended_fields, label, "champ")
        date_patterns[field] = p.regex(pattern, label)

    templates = p.get(raw, "templates", dict) or {}
    where = "templates"
    markers = [(section, p.regex(pattern, f"{where}.marqueurs_section ({section})"))
               for section, pattern in p.records(templates, "marqueurs_section", where, ("section", "motif"))]
    sections = {section for section, _ in markers}
    checkbox_rules = []
    for section, label, field in p.records(templates, "cases_a_cocher", where, ("section", "libelle", "champ")):
        p.check_known(section, sections, f"{where}.cases_a_cocher", "section")
        p.check_known(field, known_fields, f"{where}.cases_a_cocher", "champ")
        checkbox_rules.append((section, norm(label), field))
    two_option_rules = []
    for keyword, field in p.records(templates, "questions_deux_options", where, ("mot_cle", "champ")):
        p.check_known(field, known_fields, f"{where}.questions_deux_options", "champ")
        two_option_rules.append((norm(keyword), field))
    obligatory_sections = p.texts(templates, "sections_date_vaccins_obligatoires", where)
    for section in obligatory_sections:
        p.check_known(section, sections, f"{where}.sections_date_vaccins_obligatoires", "section")
    contextual = {}
    for name, alternatives in (p.get(templates, "champs_contextuels", dict, where) or {}).items():
        if not name.startswith("_"):
            contextual[name] = p.records({name: alternatives}, name, f"{where}.champs_contextuels",
                                         ("si_present", "valeur"))
    option_labels = p.get(templates, "libelles_options", dict, where) or {}

    mapping = Mapping(
        common_headers={k: p.get(common, k, str, "colonnes_communes") for k in COMMON_KEYS},
        classification={k: norm(p.get(classification, k, str, "classification")) for k in CLASSIFICATION_KEYS},
        camp_headers={k: p.texts(camp, k, "colonnes_camp") for k in CAMP_KEYS},
        branches=branches,
        default_section=p.get(raw, "section_par_defaut", str) or "",
        choice_keywords=choice_keywords,
        recommended_order=order,
        recommended_other=other,
        recommended_date_patterns=date_patterns,
        template_prefix=p.get(templates, "prefixe_fichier", str, where) or "",
        section_markers=markers,
        checkbox_rules=checkbox_rules,
        two_option_rules=two_option_rules,
        option_labels={str(k).upper(): str(v) for k, v in option_labels.items()},
        obligatory_date_sections=frozenset(obligatory_sections),
        contextual_placeholders=contextual,
        checked_box=p.get(templates, "case_cochee", str, where) or "",
        unchecked_box=p.get(templates, "case_vide", str, where) or "",
        box_fallback_font=p.get(templates, "police_cases", str, where) or "",
    )
    for key, keyword in mapping.classification.items():
        if key in classification and not keyword:
            p.errors.append(f"« classification.{key} » ne doit pas être vide")
    if p.errors:
        raise MappingError(f"{MAPPING_FILENAME} contient des erreurs :\n- " + "\n- ".join(p.errors))
    return mapping


def load_mapping(path: Path) -> Mapping:
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise MappingError(f"Impossible de lire {path} : {exc}") from exc
    except json.JSONDecodeError as exc:
        raise MappingError(f"{path.name} n'est pas un JSON valide (ligne {exc.lineno}, colonne {exc.colno}) : "
                           f"{exc.msg}.\nVérifiez les guillemets, virgules et accolades autour de cette position.") from exc
    return _parse(raw)
