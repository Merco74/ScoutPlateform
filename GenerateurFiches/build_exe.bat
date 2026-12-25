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
REM mapping.json est aussi embarque dans l'exe : il le recree a cote de lui s'il a ete supprime.
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --add-data "mapping.json;." --name GenerateurFiches main.py || goto :error

echo Copie de la configuration et des templates dans dist ...
copy /Y "mapping.json" "dist\mapping.json" >nul || goto :error
REM dist\Template est remplace entierement : un template renomme ou supprime dans le projet
REM ne doit pas y subsister (chaque .docx du dossier produit un document). dist\Documents est conserve.
if exist "dist\Template" rmdir /S /Q "dist\Template"
if exist "dist\Template" (
    echo Impossible de remplacer dist\Template : un template est peut-etre ouvert dans Word.
    goto :error
)
xcopy "Template\*.docx" "dist\Template\" /I /Q /Y >nul || goto :error

echo.
echo Dossier pret a l'emploi : dist\
echo     GenerateurFiches.exe
echo     mapping.json      (configuration modifiable)
echo     Template\         (modeles des documents)
echo Les documents seront crees dans dist\Documents. Copiez tout le dossier dist pour l'installer ailleurs.
echo Attention : dist\mapping.json et dist\Template sont remplaces a chaque construction,
echo modifiez les versions du projet pour que vos changements soient conserves.
exit /b 0

:error
echo.
echo ECHEC de la construction (voir les messages ci-dessus).
exit /b 1
