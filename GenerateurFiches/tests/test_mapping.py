import json
from pathlib import Path

import pytest

from generateur.mapping import MappingError, ensure_mapping_file, load_mapping

from conftest import PROJECT_DIR

DEFAULT = PROJECT_DIR / "mapping.json"


def write_variant(tmp_path: Path, change) -> Path:
    """Copie du mapping.json du projet modifiée par `change(données)`."""
    data = json.loads(DEFAULT.read_text(encoding="utf-8"))
    change(data)
    path = tmp_path / "mapping.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def test_default_mapping_is_valid():
    config = load_mapping(DEFAULT)
    assert set(config.branches) == {"louveteaux", "absent_mineur", "absent_majeur"}
    assert config.branches["absent_majeur"].section == "Encadrants"
    assert config.branches["absent_mineur"].section is None
    # mots-clés et libellés saisis avec accents : comparés sans accents
    assert config.choice_keywords["vaccins_obligatoires"]["vo_diphterie"] == ["diphterie"]
    assert ("vaccins_obligatoires", "tetracoq", "vo_tetracoq") in config.checkbox_rules
    assert config.classification["present_au_camp"] == "present"


def test_bom_accepted(tmp_path):
    path = tmp_path / "mapping.json"
    path.write_bytes(b"\xef\xbb\xbf" + DEFAULT.read_bytes())  # BOM ajouté par certains éditeurs
    load_mapping(path)


def test_invalid_json_reports_position(tmp_path):
    path = tmp_path / "mapping.json"
    path.write_text('{\n  "colonnes_communes": {\n    "horodateur": "Horodateur"\n  ,\n}', encoding="utf-8")
    with pytest.raises(MappingError, match=r"ligne \d+, colonne \d+"):
        load_mapping(path)


def test_errors_are_all_reported(tmp_path):
    def change(data):
        del data["colonnes_communes"]["horodateur"]
        data["templates"]["cases_a_cocher"][0]["champ"] = "vo_diphteri"         # faute de frappe
        data["templates"]["cases_a_cocher"][1]["section"] = "vacins_obligatoires"
        data["vaccins_recommandes"]["motifs_dates"]["vr_bcg"] = "(bcg"           # regex invalide
        data["parcours"]["louveteaux"]["mineur"] = "oui"
        data["choix_multiples"]["colonne_inexistante"] = {"x": ["y"]}

    with pytest.raises(MappingError) as error:
        load_mapping(write_variant(tmp_path, change))
    message = str(error.value)
    for expected in ("colonnes_communes.horodateur » manquant", "champ « vo_diphteri » inconnu",
                     "section « vacins_obligatoires » inconnu", "motifs_dates.vr_bcg » : expression régulière",
                     "parcours.louveteaux.mineur » doit être true ou false",
                     "colonne « colonne_inexistante » inconnu"):
        assert expected in message, message


def test_empty_classification_keyword_rejected(tmp_path):
    path = write_variant(tmp_path, lambda data: data["classification"].update(louveteaux=""))
    with pytest.raises(MappingError, match="classification.louveteaux » ne doit pas être vide"):
        load_mapping(path)


def test_comment_keys_ignored(tmp_path):
    def change(data):
        data["choix_multiples"]["_note"] = "commentaire"
        data["choix_multiples"]["maladies"]["_note"] = "commentaire"
        data["templates"]["champs_contextuels"]["_note"] = "commentaire"

    load_mapping(write_variant(tmp_path, change))


def test_ensure_mapping_file(tmp_path):
    path, created = ensure_mapping_file(tmp_path)
    assert created and path.read_bytes() == DEFAULT.read_bytes()
    path.write_text("{}", encoding="utf-8")  # une version modifiée n'est jamais écrasée
    assert ensure_mapping_file(tmp_path) == (path, False)
    assert path.read_text(encoding="utf-8") == "{}"
