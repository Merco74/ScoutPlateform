"""Normalisation des valeurs saisies dans le formulaire (textes libres, nombres Excel...)."""

import re
import unicodedata
from datetime import date, datetime

MOIS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
           "août", "septembre", "octobre", "novembre", "décembre"]

# Numéro français : 0X XX XX XX XX, avec séparateurs facultatifs, ou préfixe +33 / 0033
PHONE_RE = re.compile(r"(?:\+33|0033|\b0)\s*[1-9](?:[\s.\-]?\d{2}){4}\b")
_EDGE_SEPARATORS = " \t\n:;,.-/()"


def strip_accents_lower(text: str) -> str:
    """Minuscules sans accents, même longueur que le texte d'origine (1 caractère -> 1)."""
    return "".join(unicodedata.normalize("NFD", c)[0] for c in str(text)).lower()


def norm(text) -> str:
    """Texte de comparaison : minuscules, sans accents, apostrophes droites, espaces réduits."""
    if text is None:
        return ""
    text = strip_accents_lower(str(text).replace("’", "'"))
    return " ".join(text.split())


def to_text(value) -> str:
    """Valeur de cellule -> texte affichable."""
    if value is None:
        return ""
    if isinstance(value, datetime | date):
        return value.strftime("%d/%m/%Y")
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(value).replace(".", ",")
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(" ".join(line.split()) for line in text.strip().split("\n"))


def format_name(value) -> str:
    return " ".join(to_text(value).split())


def format_date(value) -> str:
    return to_text(value)


def format_long_date(value) -> str:
    """datetime -> « 26 septembre 2026 » (« 1er » pour le premier du mois)."""
    if not isinstance(value, datetime | date):
        return to_text(value)
    day = "1er" if value.day == 1 else str(value.day)
    return f"{day} {MOIS_FR[value.month - 1]} {value.year}"


def _group_phone(digits: str) -> str:
    return " ".join(digits[i:i + 2] for i in range(0, 10, 2))


def _phone_match_to_text(match: re.Match) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    if digits.startswith("0033"):
        digits = "0" + digits[4:]
    elif digits.startswith("33") and len(digits) == 11:
        digits = "0" + digits[2:]
    return _group_phone(digits) if len(digits) == 10 else match.group(0)


def format_phone(value) -> str:
    """Formate les numéros en « 06 12 34 56 78 » ; le texte autour est conservé."""
    if value is None:
        return ""
    if isinstance(value, int | float):
        digits = str(int(value))
        if len(digits) == 9:
            digits = "0" + digits
        return _group_phone(digits) if len(digits) == 10 and digits[0] == "0" else digits
    text = to_text(value)
    compact = re.sub(r"[\s.\-]", "", text)
    if re.fullmatch(r"[1-9]\d{8}", compact):  # 9 chiffres : le 0 initial a été perdu
        return _group_phone("0" + compact)
    return PHONE_RE.sub(_phone_match_to_text, text)


def format_rappel(value) -> str:
    """Date de rappel saisie librement ; corrige les nombres convertis par Excel."""
    if isinstance(value, float | int) and not isinstance(value, bool):
        digits = str(int(value))
        if len(digits) in (7, 8):  # 13032025 -> 13/03/2025
            digits = digits.zfill(8)
            return f"{digits[:2]}/{digits[2:4]}/{digits[4:]}"
        return digits
    return to_text(value)


def format_nir(value) -> str:
    """N° de sécurité sociale : supprime la notation flottante, groupe 13/15 chiffres."""
    if value is None:
        return ""
    text = str(int(value)) if isinstance(value, float | int) else to_text(value)
    digits = re.sub(r"\s", "", text)
    if re.fullmatch(r"\d{13}|\d{15}", digits):
        parts = [digits[0], digits[1:3], digits[3:5], digits[5:7], digits[7:10], digits[10:13]]
        if len(digits) == 15:
            parts.append(digits[13:])
        return " ".join(parts)
    return text


def _decimal(text: str) -> str:
    return text.rstrip("0").rstrip(".").replace(".", ",") if "." in text else text


def parse_taille_poids(value) -> tuple[str, str, bool]:
    """« 1m78 70kg », « 165cm et 52 kg »... -> (taille en cm, poids en kg, analyse complète)."""
    raw = to_text(value)
    if not raw:
        return "", "", True
    s = norm(raw).replace(",", ".")
    taille = poids = ""

    m = re.search(r"(\d{2,3}(?:\.\d+)?)\s*(?:kgs?|kilos?)\b", s)
    if m:
        poids = _decimal(m.group(1))
        s = s[:m.start()] + " " + s[m.end():]

    m = re.search(r"\b([12])\s*m(?:etres?)?\s*(\d{1,2})\b", s)  # 1m78, 1 metre 45
    if m:
        taille = str(int(m.group(1)) * 100 + int(m.group(2).ljust(2, "0")))
    else:
        m = re.search(r"\b(\d{2,3})\s*cm\b", s)
        if m:
            taille = m.group(1)
        else:
            m = (re.search(r"\b([12]\.\d{1,2})\s*(?:m\b)?", s)  # 1.78 / 1.78m
                 or re.search(r"\b([12])\s*m\b", s))              # 1m
            if m:
                taille = str(round(float(m.group(1)) * 100))
    if m and taille:
        s = s[:m.start()] + " " + s[m.end():]

    # Nombres restants sans unité : le plus grand entre 100 et 230 = taille, puis poids
    numbers = re.findall(r"\d+(?:\.\d+)?", s)
    if not taille:
        heights = [n for n in numbers if 100 <= float(n) <= 230]
        if heights:
            taille = max(heights, key=float)
            numbers.remove(taille)
    if not poids:
        weights = [n for n in numbers if 10 <= float(n) <= 150]
        if weights:
            poids = _decimal(weights[0])
    complete = bool(taille and poids)
    if not taille and not poids:
        return "", raw, False
    return taille, poids, complete


def split_medecin(value) -> tuple[str, str]:
    """« Dr Martin à Cluses 04 50 00 00 00 » -> (« Dr Martin à Cluses », « 04 50 00 00 00 »)."""
    text = to_text(value)
    if not text:
        return "", ""
    m = PHONE_RE.search(text)
    if not m:
        return text, ""
    phone = _phone_match_to_text(m)
    name = text[:m.start()] + " " + text[m.end():]
    name = re.sub(r"\b(?:t[ée]l[ée]phone|t[ée]l)\b\.?\s*:?", " ", name, flags=re.IGNORECASE)
    name = " ".join(name.split()).strip(_EDGE_SEPARATORS)
    return name, phone


_CITY_SMALL_WORDS = {"sur", "sous", "de", "des", "du", "la", "le", "les", "en", "et", "aux", "lès", "l", "d"}


def format_city(city: str) -> str:
    """« VILLE-SUR-TEST » -> « Ville-sur-Test », « MT-EXEMPLE » -> « Mt-Exemple »."""
    parts = re.split(r"([\s\-'’]+)", city.strip())
    words = []
    for i, part in enumerate(parts):
        if i % 2 or not part:  # séparateur
            words.append(part)
        elif i and part.lower() in _CITY_SMALL_WORDS:
            words.append(part.lower())
        else:
            words.append(part[0].upper() + part[1:].lower())
    return "".join(words)


def extract_ville(adresse) -> str:
    """Ville = texte qui suit le code postal (5 chiffres) dans l'adresse ; vide sinon."""
    text = to_text(adresse).replace("\n", " ")
    m = re.search(r"(?<!\d)\d{5}(?!\d)[\s,\-]*([^\d,]+)", text)
    if not m:
        return ""
    city = re.sub(r"\s+france$", "", " ".join(m.group(1).split()), flags=re.IGNORECASE)
    city = city.strip(_EDGE_SEPARATORS)
    return format_city(city) if city else ""


def choices_to_flags(value, keywords: dict[str, list[str]]) -> dict[str, bool]:
    """Réponse à cases multiples « A, B, C » -> {champ: coché ?} selon les mots-clés."""
    options = [norm(o) for o in to_text(value).split(",") if o.strip()]
    return {field: any(k in o for o in options for k in kws) for field, kws in keywords.items()}


def yes_no(value) -> bool | None:
    answer = norm(value)
    if answer.startswith("oui"):
        return True
    if answer.startswith("non"):
        return False
    return None


_SEGMENT_HEAD = re.compile(r"^(?:[\s:;,./\-]|le\b|en\b|du\b|et\b)+", re.IGNORECASE)
_SEGMENT_TAIL = re.compile(r"(?:[\s:;,./\-]|\bet\b|\ble\b)+$", re.IGNORECASE)
_MERGE_GAP = re.compile(r"^[\s,;/&+\-]*(?:et)?[\s,;/&+\-]*$")
_DATE_TOKEN = re.compile(r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}|\d{1,2}[/.\-]\d{4}|\b\d{4}\b")


def _clean_segment(text: str) -> str:
    return _SEGMENT_TAIL.sub("", _SEGMENT_HEAD.sub("", text))


def _split_other_vaccine(segment: str) -> tuple[str, str]:
    """« 2012 et méningocoque C en 2019 » -> (« 2012 », « méningocoque C en 2019 »).

    Un vaccin non listé (sans mot-clé) écrit après la date d'un vaccin listé est détaché
    pour la ligne « Autres ».
    """
    first = _DATE_TOKEN.search(segment)
    if first:
        rest = segment[first.end():]
        if re.search(r"[^\W\d_]{3,}", rest) and _DATE_TOKEN.search(rest):
            return segment[:first.end()], _clean_segment(rest)
    return segment, ""


def split_rappels_recommandes(value, checked: list[str], patterns: dict[str, re.Pattern],
                              other_field: str) -> dict[str, str]:
    """Répartit le texte libre des dates de rappel des vaccins recommandés par vaccin.

    `checked` : champs des vaccins cochés, dans l'ordre des lignes du template.
    `patterns` : motif de reconnaissance de chaque vaccin (texte minuscule sans accents).
    1 seul vaccin coché -> tout le texte pour lui. Sinon découpage selon les motifs
    (« Hépatite B 10/10/2024, ROR 2011 ») ; les vaccins non reconnus vont dans `other_field`.
    Sans motif exploitable -> tout le texte sur la 1re ligne cochée (ou `other_field` si aucune).
    """
    text = format_rappel(value)
    if not text:
        return {}
    fallback_field = checked[0] if checked else other_field
    if len(checked) == 1:
        return {fallback_field: text}

    lowered = strip_accents_lower(text)
    hits = sorted(
        (m.start(), m.end(), field)
        for field, pattern in patterns.items()
        for m in pattern.finditer(lowered)
    )
    # Fusion des mots-clés consécutifs d'un même vaccin (« Rubéole, Oreillons et Rougeole »)
    merged: list[list] = []
    for start, end, field in hits:
        if merged and merged[-1][2] == field and (
                start < merged[-1][1] or _MERGE_GAP.match(lowered[merged[-1][1]:start])):
            merged[-1][1] = max(end, merged[-1][1])
        elif not merged or start >= merged[-1][1]:
            merged.append([start, end, field])
    if not merged or re.search(r"\d", text[:merged[0][0]]):
        return {fallback_field: text}

    segments, others = [], []
    for i, (_, end, field) in enumerate(merged):
        stop = merged[i + 1][0] if i + 1 < len(merged) else len(text)
        segment = _clean_segment(text[end:stop])
        if field != other_field:
            segment, other = _split_other_vaccine(segment)
            if other:
                others.append(other)
        segments.append((field, segment))
    # Segment vide : même date que le suivant (« Hépatite B et ROR : 2015 »)
    result: dict[str, str] = {}
    following = ""
    for field, segment in reversed(segments):
        following = segment or following
        if following:
            result[field] = f"{following}, {result[field]}" if field in result else following
    if others:
        result[other_field] = ", ".join(filter(None, [result.get(other_field), *others]))
    return result or {fallback_field: text}


def sanitize_filename(name: str) -> str:
    """Nom utilisable comme fichier/dossier Windows."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name)
    cleaned = " ".join(cleaned.split()).strip(" .")
    return cleaned or "Sans nom"
