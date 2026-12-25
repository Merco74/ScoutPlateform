"""Remplissage des templates DOCX : remplacement contextuel des champs {…}.

Le moteur parcourt tous les paragraphes (corps, zones de texte, tableaux, en-têtes, pieds
de page), retrouve les placeholders même découpés sur plusieurs « runs » Word, et conserve
la mise en forme du texte remplacé. Les champs ambigus ({OUI / NON}, {DATE_RAPPEL}…) sont
résolus grâce à la section courante du document et au libellé qui les entoure.
"""

import copy
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from . import formats
from .excel_reader import Inscrit
from .mapping import Mapping

PLACEHOLDER_RE = re.compile(r"\{([^{}]+)\}")
W_P, W_R, W_T, W_RPR, W_RFONTS = qn("w:p"), qn("w:r"), qn("w:t"), qn("w:rPr"), qn("w:rFonts")
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


@dataclass
class Segment:
    """Morceau de remplacement mis en forme : case à cocher, libellé ou tabulation."""
    kind: str  # "box" | "label" | "tab"
    text: str = ""


@dataclass
class PlaceholderContext:
    name: str            # contenu des accolades, ex. « OUI / NON »
    label_after: str     # texte entre ce champ et le suivant (ou la fin du paragraphe)
    text_before: str     # texte entre le champ précédent (ou le début) et ce champ
    paragraph: str       # texte complet du paragraphe (avant remplacement)
    section: str | None  # section courante du document


Replacement = str | list[Segment]
Resolver = Callable[[PlaceholderContext], Replacement]


# ----------------------------------------------------------------------------------------
# Résolution des valeurs
# ----------------------------------------------------------------------------------------
def make_resolver(inscrit: Inscrit, config: Mapping, warn: Callable[[str], None]) -> Resolver:
    def match_checkbox_rule(section: str | None, label: str) -> str | None:
        return next((f for sec, keyword, f in config.checkbox_rules
                     if sec == section and label.startswith(keyword)), None)

    def box(checked: bool | None) -> Segment:
        return Segment("box", config.checked_box if checked else config.unchecked_box)

    def resolve_choice(ctx: PlaceholderContext) -> list[Segment]:
        label = formats.norm(ctx.label_after)
        if label:  # case unique suivie de son libellé
            field = match_checkbox_rule(ctx.section, label)
            if field is None:
                warn(f"case {{{ctx.name}}} « {ctx.label_after.strip()[:40]} » non reconnue (laissée vide)")
            return [box(inscrit.checks.get(field) if field else False)]
        # question à plusieurs options en fin de paragraphe
        field = None
        for text in (ctx.text_before, ctx.paragraph):
            question = formats.norm(text)
            field = next((f for keyword, f in config.two_option_rules if keyword in question), None)
            if field:
                break
        if field is None:
            warn(f"question {{{ctx.name}}} « {ctx.text_before.strip()[:40]} » non reconnue (laissée vide)")
        value = inscrit.checks.get(field) if field else None
        segments: list[Segment] = []
        for i, option in enumerate(o.strip() for o in ctx.name.split("/")):
            if i:
                segments.append(Segment("tab"))
            segments.append(box((value is True and i == 0) or (value is False and i == 1)))
            segments.append(Segment("label", config.option_labels.get(option.upper(), option.capitalize())))
        return segments

    def resolve_rappel(ctx: PlaceholderContext) -> str:
        if ctx.section in config.obligatory_date_sections:
            return inscrit.rappels.get("obligatoires", "")
        field = match_checkbox_rule(ctx.section, formats.norm(ctx.text_before))
        if field is None:
            warn(f"date de rappel « {ctx.text_before.strip()[:40]} » non reconnue (laissée vide)")
            return ""
        return inscrit.rappels.get(field, "")

    def resolve(ctx: PlaceholderContext) -> Replacement:
        if "/" in ctx.name:
            return resolve_choice(ctx)
        if ctx.name == "DATE_RAPPEL":
            return resolve_rappel(ctx)
        key = ctx.name
        for other, alternative in config.contextual_placeholders.get(key, []):
            if "{" + other + "}" in ctx.paragraph:
                key = alternative
        if key not in inscrit.values:
            warn(f"champ {{{ctx.name}}} inconnu (laissé vide)")
        return inscrit.values.get(key, "")

    return resolve


# ----------------------------------------------------------------------------------------
# Manipulation du XML Word
# ----------------------------------------------------------------------------------------
def _own_text_nodes(paragraph) -> list:
    """w:t du paragraphe, sans ceux des paragraphes imbriqués (zones de texte)."""
    nodes = []
    for t in paragraph.iter(W_T):
        parent = t.getparent()
        while parent is not None and parent.tag != W_P:
            parent = parent.getparent()
        if parent is paragraph:
            nodes.append(t)
    return nodes


def _detect_section(text: str, markers: list[tuple[str, re.Pattern]]) -> str | None:
    normalized = formats.norm(text)
    return next((name for name, pattern in markers if pattern.search(normalized)), None)


def _set_text(node, text: str) -> None:
    """Écrit `text` dans le w:t ; les « \\n » deviennent des sauts de ligne w:br."""
    lines = text.split("\n")
    node.text = lines[0]
    node.set(XML_SPACE, "preserve")
    anchor = node
    for line in lines[1:]:
        br, t = OxmlElement("w:br"), OxmlElement("w:t")
        t.text = line
        t.set(XML_SPACE, "preserve")
        anchor.addnext(br)
        br.addnext(t)
        anchor = t


def _new_run(rpr, segment: Segment):
    run = OxmlElement("w:r")
    if rpr is not None:
        run.append(copy.deepcopy(rpr))
    if segment.kind == "tab":
        run.append(OxmlElement("w:tab"))
    else:
        t = OxmlElement("w:t")
        t.text = segment.text
        t.set(XML_SPACE, "preserve")
        run.append(t)
    return run


def _box_rpr(run, fallback_font: str):
    rpr = copy.deepcopy(run.find(W_RPR)) if run.find(W_RPR) is not None else OxmlElement("w:rPr")
    if rpr.find(W_RFONTS) is None and fallback_font:
        fonts = OxmlElement("w:rFonts")
        for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
            fonts.set(qn(attr), fallback_font)
        rpr.insert(0, fonts)
    return rpr


def _label_rpr(nodes: list, index: int, run):
    """Mise en forme des libellés : celle du texte qui précède le champ dans le paragraphe."""
    for node in reversed(nodes[:index]):
        previous_run = node.getparent()
        if (node.text or "").strip() and previous_run is not run and previous_run.tag == W_R:
            return previous_run.find(W_RPR)
    rpr = copy.deepcopy(run.find(W_RPR)) if run.find(W_RPR) is not None else None
    if rpr is not None and rpr.find(W_RFONTS) is not None:
        rpr.remove(rpr.find(W_RFONTS))
    return rpr


def _insert_segments(nodes: list, index: int, offset: int, segments: list[Segment], box_font: str) -> None:
    """Insère des runs mis en forme à la position `offset` du w:t nodes[index]."""
    node = nodes[index]
    run = node.getparent()
    if run.tag != W_R:  # cas inattendu : texte brut
        _set_text(node, node.text[:offset] + "".join(s.text for s in segments) + node.text[offset:])
        return
    prefix, suffix = node.text[:offset], node.text[offset:]
    content = [child for child in run if child.tag != W_RPR]
    position = content.index(node)

    # Découpe du run : [avant][segments][après]
    after = copy.deepcopy(run)
    after_content = [child for child in after if child.tag != W_RPR]
    for child in after_content[:position + 1]:
        after.remove(child)
    if suffix:
        t = OxmlElement("w:t")
        t.text = suffix
        t.set(XML_SPACE, "preserve")
        rpr = after.find(W_RPR)
        after.insert(1 if rpr is not None else 0, t)
    for child in content[position + 1:]:
        run.remove(child)
    _set_text(node, prefix)

    box_rpr, label_rpr = _box_rpr(run, box_font), _label_rpr(nodes, index, run)
    anchor = run
    for segment in segments:
        new_run = _new_run(box_rpr if segment.kind == "box" else label_rpr, segment)
        anchor.addnext(new_run)
        anchor = new_run
    if any(child.tag != W_RPR for child in after):
        anchor.addnext(after)


def _locate(starts: list[int], lengths: list[int], char: int) -> int:
    return next(i for i in range(len(starts)) if starts[i] <= char < starts[i] + lengths[i])


def _replace_span(nodes, starts, lengths, begin: int, end: int, replacement: Replacement,
                  box_font: str) -> None:
    first, last = _locate(starts, lengths, begin), _locate(starts, lengths, end - 1)
    begin_offset, end_offset = begin - starts[first], end - starts[last]
    head = nodes[first].text or ""
    tail = (nodes[last].text or "")[end_offset:]
    for node in nodes[first + 1:last + 1]:
        node.text = ""
    if first != last:
        nodes[last].text = tail
        tail = ""
    if isinstance(replacement, str):
        _set_text(nodes[first], head[:begin_offset] + replacement + tail)
    else:
        nodes[first].text = head[:begin_offset] + tail
        _insert_segments(nodes, first, begin_offset, replacement, box_font)


def fill_paragraphs(root, resolve: Resolver, config: Mapping) -> None:
    section = None
    for paragraph in list(root.iter(W_P)):
        nodes = _own_text_nodes(paragraph)
        full = "".join(t.text or "" for t in nodes)
        matches = list(PLACEHOLDER_RE.finditer(full))
        if not matches:
            section = _detect_section(full, config.section_markers) or section
            continue
        lengths = [len(t.text or "") for t in nodes]
        starts = [sum(lengths[:i]) for i in range(len(nodes))]
        contexts = []
        for i, match in enumerate(matches):
            previous_end = matches[i - 1].end() if i else 0
            next_start = matches[i + 1].start() if i + 1 < len(matches) else len(full)
            contexts.append(PlaceholderContext(
                name=match.group(1).strip(),
                label_after=full[match.end():next_start],
                text_before=full[previous_end:match.start()],
                paragraph=full,
                section=section,
            ))
        # De droite à gauche : les positions des champs précédents restent valables
        for match, context in reversed(list(zip(matches, contexts))):
            _replace_span(nodes, starts, lengths, match.start(), match.end(), resolve(context),
                          config.box_fallback_font)


def _content_roots(document) -> list:
    roots = [document.element.body]
    for rel in document.part.rels.values():
        if rel.reltype in (RT.HEADER, RT.FOOTER) and not rel.is_external:
            roots.append(rel.target_part.element)
    return roots


def fill_template(template: Path, output: Path, inscrit: Inscrit, config: Mapping) -> list[str]:
    """Remplit `template` avec les données de l'inscrit et l'enregistre dans `output`.

    Retourne les avertissements (champs non reconnus), sans doublon.
    """
    document = Document(str(template))
    warnings: list[str] = []
    resolve = make_resolver(inscrit, config, warnings.append)
    for root in _content_roots(document):
        fill_paragraphs(root, resolve, config)
    document.save(str(output))
    return list(dict.fromkeys(warnings))
