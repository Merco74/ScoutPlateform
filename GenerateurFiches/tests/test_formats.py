from datetime import datetime

import pytest

from generateur import formats

from conftest import CONFIG


@pytest.mark.parametrize("value, expected", [
    ("0612345678", "06 12 34 56 78"),
    ("06.12.34.56.78 ", "06 12 34 56 78"),
    ("06 12 34 56 78", "06 12 34 56 78"),
    ("+33 6 12 34 56 78", "06 12 34 56 78"),
    (612345678.0, "06 12 34 56 78"),
    ("612345678", "06 12 34 56 78"),
    ("0612345678 (maman)", "06 12 34 56 78 (maman)"),
    ("Pas de portable", "Pas de portable"),
    (None, ""),
])
def test_format_phone(value, expected):
    assert formats.format_phone(value) == expected


@pytest.mark.parametrize("value, expected", [
    (2021.0, "2021"),
    (15042024.0, "15/04/2024"),
    (1042024.0, "01/04/2024"),
    (datetime(2024, 5, 3), "03/05/2024"),
    ("22/02/2016 ", "22/02/2016"),
    (None, ""),
])
def test_format_rappel(value, expected):
    assert formats.format_rappel(value) == expected


@pytest.mark.parametrize("value, expected", [
    (199017500012345.0, "1 99 01 75 000 123 45"),
    (1990175000123.0, "1 99 01 75 000 123"),
    ("1 99 01 75 000 123 45", "1 99 01 75 000 123 45"),
    ("Assurance privée", "Assurance privée"),
])
def test_format_nir(value, expected):
    assert formats.format_nir(value) == expected


@pytest.mark.parametrize("value, taille, poids, complete", [
    ("1m72 65kg", "172", "65", True),
    ("145cm 40kg", "145", "40", True),
    ("45kg 150cm", "150", "45", True),
    ("1.62 55kg", "162", "55", True),
    ("1,30 et 28 kg", "130", "28", True),
    ("152cm/38,5 kg", "152", "38,5", True),
    ("1 mètre 28.  24 kilos ", "128", "24", True),
    ("36kg - 1,38m", "138", "36", True),
    ("1m / 25 kg", "100", "25", True),
    ("145 35", "145", "35", True),
    ("1.55", "155", "", False),
    ("grand", "", "grand", False),
    (None, "", "", True),
])
def test_parse_taille_poids(value, taille, poids, complete):
    assert formats.parse_taille_poids(value) == (taille, poids, complete)


def test_split_medecin():
    assert formats.split_medecin("Dr Martin à Cluses 04 50 00 00 00") == ("Dr Martin à Cluses", "04 50 00 00 00")
    assert formats.split_medecin("Dr Durand - tél : 0450000000") == ("Dr Durand", "04 50 00 00 00")
    assert formats.split_medecin("Dr Sans Numéro") == ("Dr Sans Numéro", "")


@pytest.mark.parametrize("adresse, ville", [
    ("1 rue des Tests 74300 Cluses", "Cluses"),
    ("1 route du Test 74000 MT-EXEMPLE", "Mt-Exemple"),
    ("2 impasse Test, 74000 VILLE-SUR-TEST", "Ville-sur-Test"),
    ("3 chemin Test 74000 Annecy France", "Annecy"),
    ("4 allée Test\n74000 saint jean de test", "Saint Jean de Test"),
    ("5 rue Sans Code Postal", ""),
])
def test_extract_ville(adresse, ville):
    assert formats.extract_ville(adresse) == ville


def test_format_long_date():
    assert formats.format_long_date(datetime(2026, 9, 26, 9, 41)) == "26 septembre 2026"
    assert formats.format_long_date(datetime(2026, 8, 1)) == "1er août 2026"


def test_choices_to_flags():
    flags = formats.choices_to_flags("Diphtérie, Tétanos, ou DT Polio, ou Trétacoq",
                                     {"d": ["diphterie"], "p": ["poliomyelite"], "dt": ["dt polio"],
                                      "t": ["tetracoq", "tretacoq"]})
    assert flags == {"d": True, "p": False, "dt": True, "t": True}


ALL = ["vr_hepatite_b", "vr_ror", "vr_coqueluche", "vr_bcg", "vr_autres"]


@pytest.mark.parametrize("text, checked, expected", [
    ("15/03/2024", ["vr_coqueluche"], {"vr_coqueluche": "15/03/2024"}),
    ("Hépatite B 01/02/2015, ROR 03/04/2015, BCG 05/06/2014, Méningocoque 07/08/2020", ALL,
     {"vr_hepatite_b": "01/02/2015", "vr_ror": "03/04/2015", "vr_bcg": "05/06/2014",
      "vr_autres": "Méningocoque 07/08/2020"}),
    ("Hépatite B : 2010. Rougeole, oreillons et rubéole : 2013.", ["vr_hepatite_b", "vr_ror"],
     {"vr_hepatite_b": "2010", "vr_ror": "2013"}),
    ("Coqueluche 2021, Rubéole oreillons rougeole 2011 et méningocoque C en 2018", ALL,
     {"vr_coqueluche": "2021", "vr_ror": "2011", "vr_autres": "méningocoque C en 2018"}),
    ("Hépatite B et ROR : 2015", ["vr_hepatite_b", "vr_ror"],
     {"vr_hepatite_b": "2015", "vr_ror": "2015"}),
    ("2018, 2019, 2024", ["vr_hepatite_b", "vr_ror"], {"vr_hepatite_b": "2018, 2019, 2024"}),
    ("Vaccin X : 10/01/2012 / Hepatite B : 11/02/2011", ["vr_hepatite_b", "vr_ror"],
     {"vr_hepatite_b": "Vaccin X : 10/01/2012 / Hepatite B : 11/02/2011"}),
    (2025.0, [], {"vr_autres": "2025"}),
    (None, ALL, {}),
])
def test_split_rappels_recommandes(text, checked, expected):
    result = formats.split_rappels_recommandes(text, checked, CONFIG.recommended_date_patterns,
                                               CONFIG.recommended_other)
    assert result == expected


def test_sanitize_filename():
    assert formats.sanitize_filename(' DUPONT  "Jean" / Paul. ') == "DUPONT Jean Paul"
    assert formats.sanitize_filename("???") == "Sans nom"
