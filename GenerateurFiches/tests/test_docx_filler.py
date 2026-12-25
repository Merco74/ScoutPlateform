import re
from datetime import datetime
from pathlib import Path

import pytest
from docx import Document
from docx.oxml.ns import qn

from generateur.docx_filler import _own_text_nodes, fill_template
from generateur.excel_reader import Inscrit
from generateur.generator import list_templates

from conftest import CONFIG, PROJECT_DIR


def make_inscrit(**checks) -> Inscrit:
    inscrit = Inscrit(row=2, branch="louveteaux", section="Louveteaux", nom="TEST Alice",
                      horodateur=datetime(2026, 9, 26))
    inscrit.values = {key: f"<{key}>" for key in (
        "DATE_NAISSANCE", "ADRESSE_POSTALE", "ADRESSE_EMAIL", "TELEPHONE", "AUTRE_CLUB", "TAILLE",
        "POIDS", "PRECISION_ALLERGIE", "DIFFICULTE_SANTE", "ELEMENTS_PORTES", "NOM_PRENOM_MEDECIN",
        "TEL_MEDECIN", "NUM_SECU", "VILLE", "DATE_JOUR")}
    inscrit.values.update({
        "NOM_PRENOM": "TEST Alice",
        "NOM_PRENOM_SOUSSIGNE": "TEST Parent",
        "NOM_PRENOM_URGENCE": "TEST Parent",
        "TEL_URGENCE": "06 00 00 00 01",
        "NOM_PRENOM_URGENCE_2": "TEST Autre",
        "TEL_URGENCE_2": "06 00 00 00 02",
        "COMPORTEMENT": "ligne 1\nligne 2",
        "SIGNATURE": "",
    })
    inscrit.checks = {"vo_diphterie": True, "vo_tetanos": False, "mal_coqueluche": True,
                      "vr_coqueluche": False, "sexe": None, "traitement": True, **checks}
    inscrit.rappels = {"obligatoires": "01/01/2020", "vr_coqueluche": "2015"}
    return inscrit


def paragraph_texts(path: Path) -> list[str]:
    document = Document(str(path))
    return ["".join(t.text or "" for t in _own_text_nodes(p)) for p in document.element.body.iter(qn("w:p"))]


@pytest.fixture
def template(tmp_path) -> Path:
    document = Document()
    p = document.add_paragraph("Je soussigné : {")
    p.add_run("NOM_PRENOM_SOUSSIGNE}")  # placeholder découpé sur 2 runs
    document.add_paragraph("Obligatoires (cocher le ou les vaccins administrés) :")
    p = document.add_paragraph()
    p.add_run("{OUI / NON} ").font.name = "SimSun-ExtB"
    p.add_run("Diphtérie")
    p.add_run("{OUI / NON} ")
    p.add_run("Tétanos - Date dernier rappel : {DATE_RAPPEL}")
    document.add_paragraph("Recommandés (cocher le ou les vaccins administrés) :")
    document.add_paragraph("{OUI / NON} Coqueluche - Date dernier rappel : {DATE_RAPPEL}")
    document.add_paragraph("La personne inscrite a-t-il/elle déjà eu les maladies suivantes ?")
    document.add_paragraph("{OUI / NON}Coqueluche")
    p = document.add_paragraph()
    p.add_run("Sexe :")
    p.add_run("{MASCULIN / FEMININ}")
    document.add_paragraph("L’inscrit(e) suit-il/elle un traitement médical ? {OUI / NON}")
    document.add_paragraph("{COMPORTEMENT}")
    document.add_paragraph("Nom : {NOM_PRENOM_URGENCE} Tel : {TEL_URGENCE}")
    document.add_paragraph("Nom : {NOM_PRENOM_URGENCE_2} Tel : {TEL_URGENCE}")
    document.add_paragraph("{CHAMP_INCONNU}")
    path = tmp_path / "template.docx"
    document.save(str(path))
    return path


def test_fill_template(template, tmp_path):
    output = tmp_path / "out.docx"
    warnings = fill_template(template, output, make_inscrit(), CONFIG)
    texts = paragraph_texts(output)

    assert "Je soussigné : TEST Parent" in texts
    assert "☒ Diphtérie☐ Tétanos - Date dernier rappel : 01/01/2020" in texts
    assert "☐ Coqueluche - Date dernier rappel : 2015" in texts  # vaccin (section recommandés)
    assert "☒Coqueluche" in texts                                  # maladie (section maladies)
    assert "Sexe :☐Masculin☐Féminin" in texts
    assert "L’inscrit(e) suit-il/elle un traitement médical ? ☒Oui☐Non" in texts
    assert "ligne 1ligne 2" in texts
    assert "Nom : TEST Parent Tel : 06 00 00 00 01" in texts
    assert "Nom : TEST Autre Tel : 06 00 00 00 02" in texts
    assert not any("{" in t for t in texts)
    assert warnings == ["champ {CHAMP_INCONNU} inconnu (laissé vide)"]


def test_formatting(template, tmp_path):
    output = tmp_path / "out.docx"
    fill_template(template, output, make_inscrit(), CONFIG)
    body = Document(str(output)).element.body
    xml = body.xml
    assert "<w:br/>" in xml  # saut de ligne de {COMPORTEMENT}
    boxes = [r for r in body.iter(qn("w:r")) if r.findtext(qn("w:t")) in ("☒", "☐")]
    fonts = [r.find(qn("w:rPr")).find(qn("w:rFonts")).get(qn("w:ascii")) for r in boxes]
    assert fonts[0] == "SimSun-ExtB"          # police du run du template conservée
    assert set(fonts[1:]) == {"Segoe UI Symbol"}  # police de repli si aucune


TEMPLATES = list_templates(PROJECT_DIR / "Template", CONFIG.template_prefix)


@pytest.mark.skipif(not TEMPLATES, reason="dossier Template absent")
@pytest.mark.parametrize("template_path, doc_type", TEMPLATES, ids=[t for _, t in TEMPLATES])
def test_real_templates_fully_resolved(template_path, doc_type, tmp_path):
    """Tous les champs des vrais templates sont reconnus (aucun avertissement, aucun {…} restant)."""
    output = tmp_path / f"{doc_type}.docx"
    warnings = fill_template(template_path, output, make_inscrit(), CONFIG)
    assert warnings == []
    document = Document(str(output))
    roots = [document.element.body] + [rel.target_part.element for rel in document.part.rels.values()
                                       if "header" in rel.reltype or "footer" in rel.reltype]
    for root in roots:
        text = "".join(t.text or "" for t in root.iter(qn("w:t")))
        assert not re.search(r"\{[^{}]*\}", text)
