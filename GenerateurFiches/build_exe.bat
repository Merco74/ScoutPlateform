@echo off
REM Construit dist\GenerateurFiches.exe dans un environnement virtuel dedie (.venv).
REM Prerequis : Python 3.10 ou plus recent installe et accessible via la commande "python".
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creation de l'environnement virtuel .venv ...
    python -m venv .venv || goto :error
)

echo Installation des dependances ...
".venv\Scripts\python.exe" -m pip install --upgrade pip || goto :error
".venv\Scripts\python.exe" -m pip install -r requirements.txt -r requirements-dev.txt || goto :error

echo Lancement des tests ...
".venv\Scripts\python.exe" -m pytest tests -q || goto :error

echo Construction de l'executable ...
REM mapping.json est embarque comme configuration par defaut : l'exe le recopie a cote de lui
REM au premier lancement s'il est absent, puis c'est cette copie (modifiable) qui est utilisee.
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --add-data "mapping.json;." --name GenerateurFiches main.py || goto :error

echo.
echo EXE cree : dist\GenerateurFiches.exe
echo Copiez-le a cote du dossier "Template" (les documents seront crees dans "Documents").
echo La configuration modifiable mapping.json sera creee a cote de l'exe si elle est absente.
exit /b 0

:error
echo.
echo ECHEC de la construction (voir les messages ci-dessus).
exit /b 1
