# 📋 Suivi d'Architecture & Feuille de Route — Hub Frais Kenober

**Dernière mise à jour :** 16 décembre 2026  
**Objectif :** Automatiser la capture terrain des justificatifs, le renommage normé, la récupération des factures emails (SNCF, Uber) et le rapprochement comptable 3 voies (Relevé CB ↔ Google Drive ↔ MyUnisoft).

---

## 1. Architecture Technique Retenue (Hybride & Sans Serveur)

Pour garantir une capture instantanée sur téléphone sans coûts d'hébergement tout en conservant la puissance de traitement de Python sur ordinateur, le système est découpé en **3 briques** :

1. **Application Mobile (PWA sur GitHub Pages — HTML/JS pur) :**
   * Interface tactile épurée installable sur l'écran d'accueil du téléphone.
   * Compression d'image côté client avant envoi, géolocalisation GPS et mémorisation des derniers réglages (`localStorage`).
2. **Passerelle Cloud (Google Apps Script Autonome) :**
   * Webhook léger (`doGet` / `doPost`) sécurisé par clé secrète (`SECRET_KEY`), évitant toute reconnexion OAuth hebdomadaire sur mobile.
   * Interroge Google Agenda (`J-2` à `J+1`) pour suggérer le client et dépose les photos renommées directement dans Google Drive.
3. **Poste de Réconciliation PC (Python local — `pandas` + APIs Google) :**
   * Fouille Gmail pour récupérer les reçus dématérialisés (SNCF, Uber, Trainline, hôtels).
   * Croise le dossier Drive, l'export bancaire CB et l'export `.csv` de **MyUnisoft**.

### Règle de Nomenclature Standardisée
Format strict sans espaces ni caractères spéciaux :  
`[KEN|LJ]_[REFAC|NONREFAC]_[CLIENT][AAAAMMJJ][LIEU].[ext]`  
*(Exemples : `KEN_REFAC_NAVAL20261214NANTES.jpg`, `LJ_NONREFAC_PERSO20261214PARIS.pdf`)*

---

## 2. État Actuel des Développements

| Module / Composant | Statut | Détails de l'implémentation |
| :--- | :---: | :--- |
| **Interface Mobile (`docs/index.html`)** | 🟢 Prêt (Code généré) | Toggles `KEN/LJ` et `REFAC/NONREFAC`, sélecteur de clients récents, input photo natif (`capture="environment"`), prévisualisation du nom. |
| **Logique Mobile (`docs/app.js`)** | 🟢 Prêt (Code généré) | Nettoyage strict des chaînes, compression JPEG (`1600px`), géocodage inverse GPS (Nominatim), sauvegarde des préférences. |
| **Pont Apps Script (`Code.gs`)** | 🟢 Prêt (Code généré) | Réception Base64 -> création fichier Drive, lecture des événements Google Agenda >= 1h. |
| **Déploiement GitHub Pages & Script** | 🟡 À déployer | Nécessite la création du dépôt GitHub (`/docs`), l'activation de GitHub Pages et le déploiement en Web App sur `script.google.com`. |
| **Script PC Réconciliation (`reconcile.py`)** | 🟡 Base prête | Squelette Python de lecture Drive, parsing relevé CB (`FACT JJMMAA`), comparaison avec `export_myunisoft.csv` et recherche basique Gmail. |

---

## 3. Feuille de Route des Évolutions (Backlog)

### Phase 1 : Mise en service du socle (Priorité Immédiate)
- [ ] **Déployer le pont Apps Script :** Créer le projet autonome, renseigner `FOLDER_ID` et `SECRET_KEY`, déployer en Web App.
- [ ] **Publier la PWA sur GitHub Pages :** Pousser `index.html`, `app.js` et `manifest.json` dans `/docs`, renseigner l'URL du webhook sur le téléphone et ajouter à l'écran d'accueil.
- [ ] **Configurer l'accès Python PC :** Générer le `credentials.json` (Desktop App) sur Google Cloud Console pour autoriser l'accès local à Drive et Gmail.

### Phase 2 : Intelligence "Sur le Terrain" (Mobile)
- [ ] **OCR immédiat du montant TTC :** Intégrer un appel léger (API Gemini Flash ou Tesseract.js) lors de la prise de photo pour extraire le montant TTC et le fournisseur, et les stocker dans la propriété `description` du fichier Google Drive.
- [ ] **Détection contextuelle croisée (Auto-profil) :** Croiser la position GPS + l'événement Google Agenda en cours + le jour de la semaine pour pré-cocher automatiquement `KEN/LJ` et `REFAC/NONREFAC` sans action manuelle.
- [ ] **Mémoire géographique (Géofencing local) :** Associer automatiquement des habitudes aux coordonnées GPS fréquentes (ex: gare = `KEN_REFAC`, commerces de proximité = `LJ_NONREFAC`).
- [ ] **Mode "Déplacement verrouillé" :** Bouton permettant de figer le client et le lieu pendant 48h pour enchaîner les tickets (péage, repas, hôtel) en un seul tap.

### Phase 3 : Intelligence "Au Bureau" (Python PC & MyUnisoft)
- [ ] **Aspirateur Gmail & Générateur PDF (`sync_gmail.py`) :**
  - Détection automatique des factures SNCF Connect / Trainline (extraction pièce jointe PDF).
  - Conversion automatique en PDF propre (`weasyprint`) des reçus HTML (Uber, Bolt, Booking, Accor) avec renommage selon la nomenclature `KEN_...` et enrichissement via l'agenda.
- [ ] **Rapprochement 3 Voies Avancé (`smart_reconcile.py`) :**
  - Matching multi-critères : Date réelle CB (`FACT JJMMAA`) avec tolérance `J-1` à `J+3` + Montant TTC (issu de l'OCR Drive / PDF Gmail).
  - Réconciliation avec l'export MyUnisoft (`.csv` : `Nom fichier`, `Nom d'origine`, `Statut`, `Total HT`, `TVA`, `Total TTC`).
- [ ] **Détection d'anomalies comptables & refacturation :**
  - Alerte sur les lignes MyUnisoft avec `TVA == 0` sur des catégories éligibles (restauration, hébergement, péages).
  - Calcul automatique du récapitulatif mensuel des frais `KEN_REFAC` à refacturer par client.
- [ ] **Sas d'injection MyUnisoft :** Création automatique d'un dossier local (ou archive `.zip`) contenant uniquement les justificatifs `KEN_...` validés et encore absents de `export_myunisoft.csv`, prêt au glisser-déposer.

---

## 4. Structure des Données de Référence

* **Export MyUnisoft (`.csv`) :**  
  `Nom fichier` | `Nom d'origine` | `Type` | `Envoyé par` | `Date` | `Statut` | `Total HT` | `TVA` | `Total TTC`
* **Export Relevé CB :**  
  `Date` | `Libellé` *(contenant `FACT JJMMAA`)* | `Débit` | `commentaire 1..4`