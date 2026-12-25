"""Orchestration : Excel -> Documents/<Section>/<NOM Prénom>/ -> DOCX -> PDF, avec rapport."""

import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import formats
from .docx_filler import fill_template
from .excel_reader import Inscrit, read_inscriptions
from .mapping import Mapping, ensure_mapping_file, load_mapping
from .pdf_converter import open_converter

TEMPLATE_DIRNAME = "Template"
OUTPUT_DIRNAME = "Documents"

LogFn = Callable[[str, str], None]        # (niveau « info » | « warning » | « error », message)
ProgressFn = Callable[[int, int], None]   # (traités, total)


class GenerationError(Exception):
    """Erreur bloquante (pas de template, dossier inaccessible...)."""


@dataclass
class Report:
    generated: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    docx_count: int = 0
    pdf_count: int = 0
    pdf_engine: str = ""
    report_path: Path | None = None


def get_base_dir() -> Path:
    """Dossier de l'exe une fois compilé, sinon dossier du projet (celui de main.py)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def list_templates(template_dir: Path, prefix: str) -> list[tuple[Path, str]]:
    """[(chemin du template, type de document)] ; type = nom sans le préfixe (« TEMPLATE - »)."""
    templates = []
    for path in sorted(template_dir.glob("*.docx")):
        if path.name.startswith("~$"):  # fichier de verrouillage de Word
            continue
        doc_type = path.stem
        if prefix and doc_type.upper().startswith(prefix.upper()):
            doc_type = doc_type[len(prefix):]
        templates.append((path, doc_type.strip()))
    return templates


def _generate_one(inscrit: Inscrit, templates, output_dir: Path, converter, report: Report,
                  log: LogFn, config: Mapping) -> None:
    label = f"{inscrit.section} / {inscrit.nom}"
    safe_name = formats.sanitize_filename(inscrit.nom)
    folder = output_dir / formats.sanitize_filename(inscrit.section) / safe_name

    def error(message: str) -> None:
        report.errors.append(f"{label} : {message}")
        log("error", f"{label} : {message}")

    def warning(message: str) -> None:
        report.warnings.append(f"{label} : {message}")
        log("warning", f"{label} : {message}")

    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        error(f"impossible de créer le dossier ({exc})")
        return

    for message in inscrit.warnings:
        warning(message)
    docx_files = []
    for template, doc_type in templates:
        output = folder / f"{doc_type} {safe_name}.docx"
        try:
            for message in fill_template(template, output, inscrit, config):
                warning(f"{doc_type} : {message}")
            docx_files.append(output)
            report.docx_count += 1
        except PermissionError:
            error(f"{output.name} est ouvert dans une autre application, fichier non mis à jour")
        except Exception as exc:
            error(f"{output.name} : {exc}")

    if converter and docx_files:
        for message in converter.convert(docx_files):
            error(message)
        report.pdf_count += sum(1 for f in docx_files if f.with_suffix(".pdf").is_file())

    report.generated.append(label)
    log("info", f"✔ {label}")


def _write_report(report: Report, output_dir: Path, excel_path: Path) -> Path:
    now = datetime.now()
    lines = [
        f"Rapport de génération du {now:%d/%m/%Y à %H:%M}",
        f"Fichier Excel : {excel_path}",
        f"Conversion PDF : {report.pdf_engine or 'aucune'}",
        f"Personnes traitées : {len(report.generated)} | DOCX créés : {report.docx_count} | "
        f"PDF créés : {report.pdf_count}",
        "",
    ]
    for title, items in (
        ("Personnes traitées", report.generated),
        ("Personnes ignorées (présentes au camp d'été : données absentes de ce formulaire)", report.ignored),
        ("Avertissements", report.warnings),
        ("Erreurs", report.errors),
    ):
        lines.append(f"{title} ({len(items)}) :")
        lines.extend(f"  - {item}" for item in items)
        lines.append("")
    path = output_dir / f"rapport_{now:%Y-%m-%d_%H%M%S}.txt"
    path.write_text("\n".join(lines), encoding="utf-8-sig")
    return path


def generate(excel_path: Path, base_dir: Path, log: LogFn, progress: ProgressFn,
             converter_factory=open_converter) -> Report:
    """Génère les documents de tous les inscrits du fichier Excel."""
    mapping_path, created = ensure_mapping_file(base_dir)
    config = load_mapping(mapping_path)  # relu à chaque génération : modifications prises en compte
    if created:
        log("warning", f"{mapping_path.name} absent : configuration par défaut créée ({mapping_path})")
    log("info", f"Configuration : {mapping_path}")

    template_dir, output_dir = base_dir / TEMPLATE_DIRNAME, base_dir / OUTPUT_DIRNAME
    templates = list_templates(template_dir, config.template_prefix) if template_dir.is_dir() else []
    if not templates:
        raise GenerationError(f"Aucun template .docx trouvé dans le dossier :\n{template_dir}")
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise GenerationError(f"Impossible de créer le dossier {output_dir} : {exc}") from exc

    report = Report()
    log("info", f"Templates : {', '.join(t for _, t in templates)}")
    data = read_inscriptions(excel_path, config)
    log("info", f"{len(data.inscrits)} inscription(s) à générer, "
                f"{len(data.ignored)} ignorée(s) (présentes au camp d'été).")
    report.ignored = [f"{i.section or '?'} / {i.nom} (ligne {i.row})" for i in data.ignored]
    for message in data.errors:
        report.errors.append(message)
        log("error", message)
    for message in data.warnings:
        report.warnings.append(message)
        log("warning", message)

    converter, converter_error = converter_factory()
    if converter:
        report.pdf_engine = converter.name
        log("info", f"Conversion PDF avec : {converter.name}")
    else:
        report.errors.append(converter_error)
        log("error", converter_error)

    try:
        total = len(data.inscrits)
        progress(0, total)
        for done, inscrit in enumerate(data.inscrits, start=1):
            _generate_one(inscrit, templates, output_dir, converter, report, log, config)
            progress(done, total)
    finally:
        if converter:
            converter.close()

    report.report_path = _write_report(report, output_dir, excel_path)
    return report


def summary(report: Report) -> str:
    text = (f"{len(report.generated)} personne(s) traitée(s)\n"
            f"{report.docx_count} DOCX et {report.pdf_count} PDF créés\n"
            f"{len(report.ignored)} personne(s) ignorée(s) (présentes au camp d'été)\n"
            f"{len(report.warnings)} avertissement(s), {len(report.errors)} erreur(s)")
    if report.report_path:
        text += f"\n\nDétail dans : {report.report_path.name}"
    return text
