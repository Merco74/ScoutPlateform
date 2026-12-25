"""Interface graphique (tkinter) du générateur de fiches."""

import os
import queue
import subprocess
import threading
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from .excel_reader import ExcelFormatError
from .generator import (OUTPUT_DIRNAME, TEMPLATE_DIRNAME, GenerationError, generate, get_base_dir,
                        summary)
from .mapping import MAPPING_FILENAME, MappingError, ensure_mapping_file

TITLE = "Générateur de fiches d'inscription – Scouts et Guides de Cluses"
LOG_COLORS = {"info": "#202020", "warning": "#b36b00", "error": "#c00000"}


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.base_dir = get_base_dir()
        self.output_dir = self.base_dir / OUTPUT_DIRNAME
        self.messages: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None

        root.title(TITLE)
        root.geometry("860x580")
        root.minsize(640, 420)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        frame = ttk.Frame(root, padding=12)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(5, weight=1)

        ttk.Label(frame, text="1. Fichier Excel des inscriptions (réponses au formulaire) :").grid(
            row=0, column=0, columnspan=2, sticky="w")
        self.excel_path = tk.StringVar()
        ttk.Entry(frame, textvariable=self.excel_path, state="readonly").grid(
            row=1, column=0, sticky="ew", pady=4)
        ttk.Button(frame, text="Parcourir…", command=self.browse).grid(row=1, column=1, padx=(8, 0))

        ttk.Label(frame, foreground="#555555",
                  text=f"Templates lus dans : {self.base_dir / TEMPLATE_DIRNAME}\n"
                       f"Configuration : {self.base_dir / MAPPING_FILENAME}\n"
                       f"Documents créés dans : {self.output_dir}").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(4, 8))

        self.generate_button = ttk.Button(frame, text="2. Générer les documents", command=self.start)
        self.generate_button.grid(row=3, column=0, columnspan=2, sticky="w")

        self.progress = ttk.Progressbar(frame, mode="determinate")
        self.progress.grid(row=4, column=0, columnspan=2, sticky="ew", pady=8)

        self.log_view = scrolledtext.ScrolledText(frame, height=16, wrap="word", state="disabled",
                                                  font=("Segoe UI", 9))
        self.log_view.grid(row=5, column=0, columnspan=2, sticky="nsew")
        for level, color in LOG_COLORS.items():
            self.log_view.tag_configure(level, foreground=color)

        buttons = ttk.Frame(frame)
        buttons.grid(row=6, column=0, columnspan=2, sticky="e", pady=(8, 0))
        ttk.Button(buttons, text="Modifier la configuration", command=self.edit_mapping).pack(side="left")
        ttk.Button(buttons, text="Ouvrir le dossier Documents", command=self.open_output).pack(
            side="left", padx=(8, 0))

    # -- actions ---------------------------------------------------------------------------
    def browse(self) -> None:
        path = filedialog.askopenfilename(
            title="Choisir le fichier Excel des inscriptions",
            filetypes=[("Fichiers Excel", "*.xlsx"), ("Tous les fichiers", "*.*")])
        if path:
            self.excel_path.set(path)

    def start(self) -> None:
        path = Path(self.excel_path.get()) if self.excel_path.get() else None
        if path is None or not path.is_file():
            messagebox.showwarning(TITLE, "Choisissez d'abord le fichier Excel des inscriptions.")
            return
        self.generate_button.configure(state="disabled")
        self.progress.configure(value=0, maximum=1)
        self.log_view.configure(state="normal")
        self.log_view.delete("1.0", "end")
        self.log_view.configure(state="disabled")
        self.log("info", f"Fichier : {path}")
        self.worker = threading.Thread(target=self._run, args=(path,), daemon=True)
        self.worker.start()
        self.root.after(100, self._poll)

    def open_output(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(self.output_dir)

    def edit_mapping(self) -> None:
        """Ouvre mapping.json dans le Bloc-notes (le crée depuis la version par défaut si absent)."""
        try:
            path, _ = ensure_mapping_file(self.base_dir)
            subprocess.Popen(["notepad.exe", str(path)])
        except (MappingError, OSError) as exc:
            messagebox.showerror(TITLE, str(exc))

    def on_close(self) -> None:
        if self.worker and self.worker.is_alive() and not messagebox.askyesno(
                TITLE, "Une génération est en cours. Quitter quand même ?"):
            return
        self.root.destroy()

    # -- thread de travail -----------------------------------------------------------------
    def _run(self, path: Path) -> None:
        try:
            report = generate(path, self.base_dir,
                              log=lambda level, msg: self.messages.put(("log", level, msg)),
                              progress=lambda done, total: self.messages.put(("progress", done, total)))
            self.messages.put(("done", report))
        except (ExcelFormatError, GenerationError, MappingError) as exc:
            self.messages.put(("fatal", str(exc)))
        except Exception as exc:
            self.messages.put(("fatal", f"Erreur inattendue : {exc}\n\n{traceback.format_exc()}"))

    def _poll(self) -> None:
        finished = False
        while True:
            try:
                kind, *payload = self.messages.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self.log(*payload)
            elif kind == "progress":
                done, total = payload
                self.progress.configure(maximum=max(total, 1), value=done)
            elif kind == "done":
                finished = True
                self._show_report(payload[0])
            elif kind == "fatal":
                finished = True
                self.log("error", payload[0])
                messagebox.showerror(TITLE, payload[0])
        if finished:
            self.generate_button.configure(state="normal")
        else:
            self.root.after(100, self._poll)

    def _show_report(self, report) -> None:
        text = summary(report)
        self.log("info", "Terminé. " + text.replace("\n", " | "))
        if report.errors:
            messagebox.showwarning(TITLE, "Génération terminée avec des erreurs.\n\n" + text)
        else:
            messagebox.showinfo(TITLE, "Génération terminée.\n\n" + text)

    def log(self, level: str, message: str) -> None:
        self.log_view.configure(state="normal")
        self.log_view.insert("end", message + "\n", level)
        self.log_view.see("end")
        self.log_view.configure(state="disabled")


def main() -> None:
    try:  # affichage net sur les écrans haute résolution
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    App(root)
    root.mainloop()
