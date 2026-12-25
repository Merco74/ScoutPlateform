import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from generateur.mapping import load_mapping  # noqa: E402

# Configuration réelle du projet (mapping.json à la racine)
CONFIG = load_mapping(PROJECT_DIR / "mapping.json")
