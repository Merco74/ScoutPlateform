"""Test d'intégration sur un Excel synthétique (données fictives uniquement)."""

import shutil
from datetime import datetime
from pathlib import Path

import openpyxl
import pytest
from docx import Document
from docx.oxml.ns import qn

from generateur.docx_filler import _own_text_nodes
from generateur.excel_reader import ExcelFormatError, read_inscriptions
from generateur.generator import generate, summary

from conftest import CONFIG, PROJECT_DIR


def all_headers() -> list[str]:
    headers = list(CONFIG.common_headers.values())
    for names in CONFIG.camp_headers.values():
        headers += names
    for branch in CONFIG.branches.values():
        headers += [h for h in branch.columns.values() if h]
    return list(dict.fromkeys(headers))


def detail_row(branch: str, nom: str, **overrides) -> dict:
    h = CONFIG.branches[branch].columns
    row = {
        h["nom"]: nom,
        h["date_naissance"]: datetime(2015, 3, 4),
        h["adresse"]: "1 rue du Test 74300 CLUSES",
        h["telephone"]: 612345678.0,
        h["email_inscrit"]: "inscrit@example.test",
        h["club"]: "Ski",
        h["urgence1_nom"]: "TEST Parent",
        h["urgence1_tel"]: "06.00.00.00.01",
        h["urgence2_nom"]: "TEST Autre",
        h["urgence2_tel"]: "0600000002",
        h["vaccins_obligatoires"]: "Diphtérie, Tétanos, Poliomyélite",
        h["rappel_obligatoires"]: 2021.0,
        h["vaccins_recommandes"]: "Hépatite B, Coqueluche",
        h["rappel_recommandes"]: "Hépatite B 2016, Coqueluche 2018",
        h["taille_poids"]: "1m40 35kg",
        h["traitement"]: "Non",
        h["maladies"]: "Varicelle, Otite",
        h["allergies"]: "Non",
        h["medecin"]: "Dr Test 04 50 00 00 00",
        h["num_secu"]: 199017500012345.0,
        h["droit_image"]: "Oui",
        h["transport"]: "Oui",
    }
    row.update(overrides)
    return row


LOUVETEAUX = "A la section louveteaux (possible pour les enfants nés avant le 1er janvier 2019)"
ABSENT = "Absente au camp d'été des Scouts ou Guides 2026"
PRESENT = "Présente au camp d'été des Scouts ou Guides 2026"
C = CONFIG.common_headers


@pytest.fixture
def base_dir(tmp_path) -> Path:
    shutil.copytree(PROJECT_DIR / "Template", tmp_path / "Template")
    rows = [
        {C["horodateur"]: datetime(2026, 9, 26, 10), C["branche"]: LOUVETEAUX,
         **detail_row("louveteaux", "TEST Alice")},
        {C["horodateur"]: datetime(2026, 9, 20), C["branche"]: LOUVETEAUX,  # doublon plus ancien
         **detail_row("louveteaux", "TEST  Alice")},
        {C["horodateur"]: datetime(2026, 10, 1), C["branche"]: ABSENT,
         C["majeur_absent"]: "Est mineur au moment de l'inscription",
         CONFIG.branches["absent_mineur"].columns["troupe"]: "Guides",
         **detail_row("absent_mineur", "TEST Béatrice")},
        {C["horodateur"]: datetime(2026, 10, 2), C["branche"]: ABSENT,
         C["majeur_absent"]: "Est majeur au moment de l'inscription",
         **detail_row("absent_majeur", "TEST Charles")},
        {C["horodateur"]: datetime(2026, 10, 3), C["branche"]: PRESENT,
         CONFIG.camp_headers["nom"][0]: "TEST Camp", CONFIG.camp_headers["troupe"][0]: "Scouts"},
        {C["horodateur"]: datetime(2026, 10, 4), C["branche"]: "Réponse inattendue"},
    ]
    headers = all_headers()
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(headers)
    for row in rows:
        sheet.append([row.get(h) for h in headers])
    workbook.save(tmp_path / "inscriptions.xlsx")
    return tmp_path


class FakeConverter:
    name = "Faux convertisseur"

    def convert(self, docx_paths):
        for path in docx_paths:
            path.with_suffix(".pdf").write_bytes(b"%PDF-test")
        return []

    def close(self):
        pass


def texts(path: Path) -> str:
    body = Document(str(path)).element.body
    return "\n".join("".join(t.text or "" for t in _own_text_nodes(p)) for p in body.iter(qn("w:p")))


def test_generate(base_dir):
    logs = []
    report = generate(base_dir / "inscriptions.xlsx", base_dir, log=lambda lvl, msg: logs.append((lvl, msg)),
                      progress=lambda done, total: None, converter_factory=lambda: (FakeConverter(), None))

    # mapping.json absent du dossier : la configuration par défaut y a été recopiée
    assert (base_dir / "mapping.json").is_file()
    assert any(lvl == "warning" and "configuration par défaut créée" in msg for lvl, msg in logs)

    documents = base_dir / "Documents"
    for section, nom in (("Louveteaux", "TEST Alice"), ("Guides", "TEST Béatrice"),
                         ("Encadrants", "TEST Charles")):
        files = sorted(p.name for p in (documents / section / nom).iterdir())
        assert len(files) == 6, files
        assert f"Fiche d_inscription {nom}.pdf" in files
    assert report.generated == ["Encadrants / TEST Charles", "Guides / TEST Béatrice", "Louveteaux / TEST Alice"]
    assert report.docx_count == 9 and report.pdf_count == 9
    assert report.ignored == ["Scouts / TEST Camp (ligne 6)"]
    assert report.errors == ["Ligne 7 : type d'inscription non reconnu"]
    assert any("doublon" in w for w in report.warnings)
    assert report.report_path.is_file()
    assert "3 personne(s) traitée(s)" in summary(report)

    folder = documents / "Louveteaux" / "TEST Alice"
    inscription = texts(folder / "Fiche d_inscription TEST Alice.docx")
    assert "Nom et prénom :  TEST AliceNé le : 04/03/2015" in inscription
    assert "Téléphone : 06 12 34 56 78" in inscription
    assert "☒Oui☐Non" in inscription and "Ski" in inscription
    assert "Fait à Cluses, le 26 septembre 2026" in inscription

    sanitaire = texts(folder / "Fiche sanitaire de liaison TEST Alice.docx")
    assert "☒ Hépatite B - Date dernier rappel : 2016" in sanitaire
    assert "☒ Coqueluche - Date dernier rappel : 2018" in sanitaire
    assert "☐ BCG" in sanitaire
    assert "140 cm" in sanitaire and "35 kg" in sanitaire
    assert "Numéro de sécurité sociale : 1 99 01 75 000 123 45" in sanitaire
    assert "Téléphone : 06 00 00 00 02" in sanitaire

    autorisations = texts(folder / "Autorisations TEST Alice.docx")
    assert "Je soussigné : TEST Parent" in autorisations
    majeur = texts(documents / "Encadrants" / "TEST Charles" / "Autorisations TEST Charles.docx")
    assert "Je soussigné : \n" in majeur + "\n"


def test_missing_columns(tmp_path):
    workbook = openpyxl.Workbook()
    workbook.active.append(["Horodateur", "Une autre colonne"])
    workbook.save(tmp_path / "autre.xlsx")
    with pytest.raises(ExcelFormatError, match="Colonnes introuvables"):
        read_inscriptions(tmp_path / "autre.xlsx", CONFIG)
