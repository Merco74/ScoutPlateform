"""Conversion DOCX -> PDF : Microsoft Word (COM) en priorité, sinon LibreOffice."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

NO_CONVERTER_MESSAGE = ("Aucun logiciel de conversion PDF trouvé (ni Microsoft Word, ni LibreOffice) : "
                        "les DOCX ont été créés, mais pas les PDF.")
WD_EXPORT_FORMAT_PDF = 17
LIBREOFFICE_TIMEOUT_S = 120


class PdfConversionError(Exception):
    pass


def _remove_existing(pdf: Path) -> None:
    try:
        pdf.unlink(missing_ok=True)
    except PermissionError as exc:
        raise PdfConversionError(f"{pdf.name} : fichier ouvert dans une autre application") from exc


class WordConverter:
    """Une seule instance de Word, invisible, pour tout le lot. À créer dans le thread qui convertit."""

    name = "Microsoft Word"

    def __init__(self):
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        self._pythoncom = pythoncom
        try:
            self._word = win32com.client.DispatchEx("Word.Application")
            self._word.Visible = False
            self._word.DisplayAlerts = 0
        except Exception:
            pythoncom.CoUninitialize()
            raise

    def convert(self, docx_paths: list[Path]) -> list[str]:
        errors = []
        for docx in docx_paths:
            pdf = docx.with_suffix(".pdf")
            document = None
            try:
                _remove_existing(pdf)
                document = self._word.Documents.Open(str(docx.resolve()), False, True, False)
                document.ExportAsFixedFormat(str(pdf.resolve()), WD_EXPORT_FORMAT_PDF)
            except PdfConversionError as exc:
                errors.append(str(exc))
            except Exception as exc:
                errors.append(f"{pdf.name} : échec de la conversion par Word ({exc})")
            finally:
                if document is not None:
                    try:
                        document.Close(False)
                    except Exception:
                        pass
        return errors

    def close(self) -> None:
        try:
            self._word.Quit()
        except Exception:
            pass
        self._pythoncom.CoUninitialize()


def find_soffice() -> str | None:
    found = shutil.which("soffice") or shutil.which("soffice.exe")
    if found:
        return found
    for env in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        base = os.environ.get(env)
        if base:
            candidate = Path(base) / "LibreOffice" / "program" / "soffice.exe"
            if candidate.is_file():
                return str(candidate)
    return None


class LibreOfficeConverter:
    name = "LibreOffice"

    def __init__(self, soffice: str):
        self._soffice = soffice
        # Profil dédié : la conversion fonctionne même si LibreOffice est déjà ouvert
        self._profile = (Path(tempfile.gettempdir()) / "generateur_fiches_libreoffice").as_uri()

    def convert(self, docx_paths: list[Path]) -> list[str]:
        errors = []
        by_folder: dict[Path, list[Path]] = {}
        for docx in docx_paths:
            try:
                _remove_existing(docx.with_suffix(".pdf"))
                by_folder.setdefault(docx.parent, []).append(docx)
            except PdfConversionError as exc:
                errors.append(str(exc))
        for folder, files in by_folder.items():
            command = [self._soffice, f"-env:UserInstallation={self._profile}", "--headless",
                       "--norestore", "--convert-to", "pdf", "--outdir", str(folder),
                       *(str(f) for f in files)]
            try:
                subprocess.run(command, capture_output=True, timeout=LIBREOFFICE_TIMEOUT_S, check=False,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except subprocess.TimeoutExpired:
                errors.append(f"{folder.name} : LibreOffice n'a pas répondu en {LIBREOFFICE_TIMEOUT_S} s")
                continue
            except OSError as exc:
                errors.append(f"{folder.name} : impossible de lancer LibreOffice ({exc})")
                continue
            errors.extend(f"{f.with_suffix('.pdf').name} : échec de la conversion par LibreOffice"
                          for f in files if not f.with_suffix(".pdf").is_file())
        return errors

    def close(self) -> None:
        pass


def open_converter():
    """Retourne (convertisseur, None) ou (None, message d'erreur)."""
    try:
        return WordConverter(), None
    except Exception:
        pass
    soffice = find_soffice()
    if soffice:
        return LibreOfficeConverter(soffice), None
    return None, NO_CONVERTER_MESSAGE
