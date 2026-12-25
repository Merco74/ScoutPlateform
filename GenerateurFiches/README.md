# Générateur de fiches d'inscription – Scouts et Guides de Cluses

Application Windows qui transforme le fichier Excel des réponses au formulaire d'inscription en
documents prêts à imprimer : pour chaque inscrit, **Fiche d'inscription**, **Fiche sanitaire de
liaison** et **Autorisations**, en **DOCX** et en **PDF**.

## Utilisation

1. Copier le dossier `dist` produit par `build_exe.bat` : il contient tout le nécessaire.
   ```
   dist/
   ├── GenerateurFiches.exe
   ├── mapping.json          (configuration ; recréée par l'exe si elle est supprimée)
   └── Template/
       ├── TEMPLATE - Fiche d_inscription.docx
       ├── TEMPLATE - Fiche sanitaire de liaison.docx
       └── TEMPLATE - Autorisations.docx
   ```
2. Lancer l'exe, cliquer sur **Parcourir…** et choisir le fichier Excel des réponses.
3. Cliquer sur **Générer les documents**. Le journal affiche l'avancement, les avertissements et
   les erreurs ; un récapitulatif s'affiche à la fin.
4. Les documents sont créés dans `Documents/<Section>/<NOM Prénom>/` :
   ```
   Documents/
   ├── Louveteaux/DUPONT Marie/
   │   ├── Fiche d_inscription DUPONT Marie.docx / .pdf
   │   ├── Fiche sanitaire de liaison DUPONT Marie.docx / .pdf
   │   └── Autorisations DUPONT Marie.docx / .pdf
   ├── Scouts/…   ├── Guides/…   └── Encadrants/…
   └── rapport_<date>.txt      (détail : personnes traitées, ignorées, avertissements, erreurs)
   ```
   Relancer la génération écrase les fichiers existants (fermez-les avant dans Word).

### Conversion PDF
Elle utilise **Microsoft Word** s'il est installé, sinon **LibreOffice**. Sans l'un des deux,
seuls les DOCX sont créés et une erreur l'indique.

## Règles de remplissage

- Le formulaire comporte plusieurs parcours. Les **Louveteaux** et les **Scouts/Guides absents du camp
  d'été** ont toutes leurs données dans le fichier et sont générés. Les **personnes présentes au camp
  d'été** n'ont que leur nom et leur email dans ce formulaire : elles sont **ignorées** et listées
  dans le rapport.
- Section : Louveteaux ; Scouts ou Guides (selon la troupe choisie) ; majeurs absents au camp → Encadrants.
- Les champs `{…}` des templates sont remplacés en gardant leur mise en forme. Les cases
  `{OUI / NON}` deviennent ☒ ou ☐ selon la réponse ; leur sens est déterminé par la rubrique du
  document (vaccins obligatoires, recommandés, maladies, allergies…) et par le libellé qui suit.
- Mise en forme automatique : téléphones (`06 12 34 56 78`), n° de sécurité sociale, dates,
  taille et poids extraits du texte libre, nom et téléphone du médecin séparés, ville extraite de
  l'adresse (après le code postal), date du jour = date de la réponse au formulaire.
- Dates de rappel des vaccins recommandés : le texte libre est découpé par vaccin grâce aux
  mots-clés (Hépatite, ROR/Rubéole…, Coqueluche, BCG, Autres). Les autres vaccins cités
  (méningocoque, pneumocoque…) vont sur la ligne « Autres ». Si le découpage est impossible, tout
  le texte est mis sur la ligne du premier vaccin coché.
- Non demandés dans le formulaire, donc laissés vides : **Sexe**, autorisations
  **Hospitalisation** / **Intervention chirurgicale** (à cocher par le signataire), **Signature**.
- « Je soussigné » = le représentant légal pour un mineur, vide pour un majeur.
- Si une personne a répondu plusieurs fois, seule la réponse la plus récente est utilisée.

## Adapter à un nouveau formulaire ou de nouveaux templates (sans recompiler)

Tout se règle dans **`mapping.json`**, à côté de l'exe. Le bouton **Modifier la configuration** de
l'application l'ouvre dans le Bloc-notes. Il est relu à chaque génération : il suffit d'enregistrer
puis de relancer. S'il est supprimé, l'exe recrée la version par défaut qu'il embarque.

| Clé | Contenu |
|---|---|
| `colonnes_communes`, `colonnes_camp` | en-têtes Excel communs à tous les parcours / du parcours « camp d'été » |
| `classification` | mots-clés qui reconnaissent le parcours dans la colonne « L'inscription concerne… » |
| `parcours` | pour chaque parcours : sous-dossier (`section`), `mineur`, et en-tête Excel de chaque donnée (`null` = absente) |
| `choix_multiples` | mots-clés des réponses à cases (vaccins, maladies, allergies) |
| `vaccins_recommandes` | découpage du texte libre des dates de rappel |
| `templates` | rubriques des templates, règles des cases à cocher `{OUI / NON}`, libellés, symboles ☒/☐ |

- En-têtes Excel : comparés sans tenir compte des espaces multiples, des apostrophes ni de l'année
  scolaire (« 2026/27 »). Un texte suffit s'il est le seul en-tête à commencer ainsi.
- Mots-clés et libellés : comparés en minuscules et sans accents.
- Les clés commençant par `_` sont des commentaires.
- En cas d'erreur (JSON mal formé, clé manquante, faute de frappe dans un nom de champ ou de rubrique,
  expression invalide), l'application liste précisément les problèmes au lieu de générer.
- Si une colonne attendue manque dans le fichier Excel, l'application s'arrête et liste les colonnes
  introuvables.

Les templates peuvent être modifiés sans recompiler (texte, mise en page) tant que les champs
`{…}` gardent les mêmes noms.

## Développement

```bat
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m pytest tests          :: tests (données fictives uniquement)
python main.py                  :: lancer l'application sans compiler
build_exe.bat                   :: construire dist\ (exe + mapping.json + Template\)
```

`build_exe.bat` remplace `dist\mapping.json` et `dist\Template` à chaque construction (les
documents déjà générés dans `dist\Documents` sont conservés) : modifiez les versions du projet.

| Fichier | Rôle |
|---|---|
| `main.py` | point d'entrée |
| `generateur/gui.py` | interface tkinter (traitement dans un thread) |
| `generateur/excel_reader.py` | lecture de l'Excel, identification du parcours, données par inscrit |
| `generateur/formats.py` | normalisation des valeurs saisies |
| `generateur/docx_filler.py` | remplacement des champs dans les DOCX |
| `generateur/pdf_converter.py` | conversion PDF (Word puis LibreOffice) |
| `generateur/generator.py` | orchestration, dossiers, rapport |
| `generateur/mapping.py` | chargement et validation de `mapping.json` |
| `mapping.json` | configuration par défaut (embarquée dans l'exe) |
