# 📋 Suivi d'Architecture & Feuille de Route — Hub Frais Kenober

**Dernière mise à jour :** 18 décembre 2026  
*Objectif :** Automatiser la capture terrain des justificatifs, le renommage normé **sans underscore ni caractères spéciaux**, la récupération centralisée des factures emails (SNCF, Uber, Booking, etc.) et le rapprochement comptable 3 voies (Relevé CB ↔ Google Drive ↔ MyUnisoft), sans recréer de fichier Google Sheet « obèse ».

## 1. Architecture Technique Retenue (Hybride & Centralisée sur Kenober)

Pour garantir une capture instantanée sur téléphone sans coûts d'hébergement tout en conservant la puissance de traitement de Python sur ordinateur, le système est découpé en **3 briques** :

1. **Application Mobile (PWA sur GitHub Pages — `docs/`) :**
   - Interface tactile installable sur l'écran d'accueil du téléphone (thème Kenober `#FFCC00`).
   - Compression d'image côté client (`1400px`), géolocalisation GPS (Nominatim) et mémorisation des réglages (`localStorage`).
   - Capture en 2 temps : envoi pour analyse OCR/Agenda → validation rapide des champs pré-remplis → dépôt final renommé sur Drive.
2. **Passerelle Cloud (Google Apps Script sur `laurent@kenober.fr`) :**
   - Webhook léger (`doPost`) sécurisé par clé secrète (`SECRET_KEY`), évitant toute reconnexion OAuth hebdomadaire sur mobile.
   - **OCR instantané** (service natif Google Drive gratuit + fallback **Gemini Flash**) pour extraire Fournisseur, Montant TTC, Date (formats FR/EN/ISO) et Ville.
   - Interroge simultanément les **2 agendas professionnels** (`laurent@kenober.fr` + `laurent.jacques@nextlevelformation.fr`), ignore les événements perso et applique la **règle Hôtel J-1**.
   - **Mini-relais email** (15 lignes) sur les comptes secondaires (`lolojacques@gmail.com`, `nextlevelformation`) transférant uniquement les mails labellisés `PDF` vers `laurent@kenober.fr`. *(Capture via album Google Photos abandonnée.)*
3. **Poste de Réconciliation PC (Python local modulaire — `pc_reconciliation/`) :**
   - Serveur HTTP local (`dashboard.py`) + interface web temps réel (`web/index.html`, Tailwind).
   - **Cache local persistant** (`config/drive_index.json`) pour un chargement instantané sans rescanner Drive à chaque ouverture.
   - **Aspiration Gmail centralisée et ciblée** par libellés (`A TRAITER`, `PDF`) et tags sujets (`[FRAIS]` / `[FRIAS]`), extraction du **PNR SNCF** et dictionnaire dynamique de fournisseurs (`config/ref_data.json`).
   - **Arbitrage & persistance** : filtre par date de début (`date_from`), détection des doublons multi-dossiers (Mail vs Dossiers Clients) et validations/rejets manuels (`✅✅` stockés dans `config/manual_decisions.json`).

### Règle de Nomenclature Standardisée (Compatible MyUnisoft)
Format strict **sans espaces, sans accents et sans underscores (`_`)** :  
`[KEN|LJ][REFAC|NONREFAC][CLIENT][AAAAMMJJ][LIEU][FOURNISSEUR][MONTANTEUR].[ext]`  
*(Exemples : `KENREFACNAVAL20261214NANTESSNCF84EUR50.pdf`, `KENNONREFACSTRUCTURE20261214FRANCEOPENAI24EUR00.pdf`)*

---

## 2. Arborescence du Projet

```text
kenober-frais-hub/
├── docs/                          # PWA Mobile (GitHub Pages)
│   ├── index.html
│   ├── app.js
│   ├── manifest.json
│   └── icon.png
├── apps_script/
│   ├── Code.gs                    # Pont mobile sur laurent@kenober.fr (OCR + 2 Agendas + Drive)
│   └── relay_forward.gs           # Mini-relais email sur lolojacques / nextlevel
├── pc_reconciliation/
│   ├── config/
│   │   ├── settings.json          # IDs Drive/Sheet, date_from, libellés Gmail (ignoré par git)
│   │   ├── ref_data.json          # Villes, clients, règles fournisseurs OCR complètes
│   │   ├── folders.json           # Dossiers clients Drive retenus (ignoré par git)
│   │   ├── platforms.json         # URLs, logins et mémos plateformes (ignoré par git)
│   │   ├── drive_index.json       # Cache local de l'index Drive (ignoré par git)
│   │   └── manual_decisions.json  # Validations / rejets manuels ✅✅ (ignoré par git)
│   ├── core/
│   │   ├── google_auth.py         # OAuth Google (Drive, Gmail, Sheets, Calendar)
│   │   ├── drive_scanner.py       # Scan récursif (Laurent/Lolo) + cache JSON
│   │   ├── gmail_sync.py          # Aspiration ciblée par libellés + PNR SNCF
│   │   └── reconciler.py          # Rapprochement CB / Drive / MyUnisoft / Doublons / Sas local
│   ├── web/
│   │   └── index.html             # Dashboard web local (Tailwind)
│   ├── dashboard.py               # Serveur HTTP local et routes API
│   └── A_Uploader_MyUnisoft/      # Sas local pour glisser-déposer vers MyUnisoft
└── README.md
---
## 3. État Actuel des Développements

| Module / Composant | Statut | Détails de l'implémentation |
| :--- | :---: | :--- |
| **Interface & Logique Mobile (`docs/`)** | 🟢 Opérationnel | Capture 2 temps, toggles `KEN/LJ` & `REFAC/NONREFAC`, compression image, GPS, nomenclature sans underscore, fallback date du jour. |
| **Pont Apps Script (`Code.gs`)** | 🟢 Opérationnel | Hébergé sur `laurent@kenober.fr`, OCR Drive API (+ Gemini Flash optionnel), 2 agendas, règle Hôtel J-1, exclusions perso. |
| **Relais Email (`relay_forward.gs`)** | 🟢 Prêt | Transfert simple des mails labellisés `PDF` vers `laurent@kenober.fr` (suppression de toute la logique Google Photos). |
| **Backend PC Modulaire (`core/`)** | 🟢 Opérationnel | Découplé (`google_auth`, `drive_scanner`, `gmail_sync`, `reconciler`), cache local `drive_index.json`, dictionnaire fournisseurs complet. |
| **Dashboard Web PC (`web/index.html`)** | 🟡 En cours de finalisation | Filtre `date_from`, gestion des doublons multi-dossiers, double coche manuelle `✅✅`, bouton Rescanner Drive, ouverture sas MyUnisoft et bandeau de logs à finaliser. |

---

## 4. Feuille de Route des Évolutions (Backlog)

### Phase 1 : Finalisation du Socle & Fiabilité UI (En cours)
- [x] Abandonner la capture par album Google Photos et centraliser les droits fichiers sur `laurent@kenober.fr`.
- [x] Passer à une nomenclature stricte sans underscore (`_`).
- [x] Remplacer la recherche Gmail floue par l'aspiration ciblée par libellés (`A TRAITER` / `PDF`) et extraction PNR SNCF.
- [x] Mettre en place le cache local (`drive_index.json`) et la persistance des arbitrages manuels (`manual_decisions.json`).
- [ ] **Finaliser les retours visuels PC :** Bandeau de dernier log en direct dans `web/index.html`, ouverture fiable de `A_Uploader_MyUnisoft` via `explorer.exe` et retour immédiat sur `Rescanner Drive`.

### Phase 2 : Export Client, Frais Orphelins & Mises à jour
- [ ] **Génération de PDF de note de frais client :** Cases à cocher par ligne dans le Dashboard + bouton « Exporter PDF client » générant une page récapitulative suivie de la fusion des justificatifs sélectionnés.
- [ ] **Onglet « Frais hors banque » (orphelins Drive) :** Lister tous les justificatifs présents sur Drive mais non rattachés à une ligne du relevé bancaire (CB perso, espèces, débit différé) pour les « recoller » dès l'arrivée du débit.
- [ ] **Import direct des exports Banque / MyUnisoft :** Zone drag & drop dans l'interface web pour charger un nouveau CSV/XLSX sans manipuler manuellement `export_myunisoft.csv` ou le Google Sheet.
- [ ] **Édition en ligne du Google Sheet CB (`gid=47503263`) :** Passer le scope Sheets en lecture/écriture (`https://www.googleapis.com/auth/spreadsheets`) et ajouter un formulaire d'édition rapide (client, date, montant, commentaires) par ligne.

### Phase 3 : Confort Visuel & Contrôles Comptables
- [ ] **Aperçu intégré (PDF/Image) dans le Dashboard PC :** Volet de prévisualisation rapide (prévu en dernier, après stabilisation complète de l'interface) pour arbitrer les doublons sans ouvrir d'onglet externe.
- [ ] **Détection d'anomalies comptables :** Alerte sur les lignes MyUnisoft avec `TVA == 0` sur les catégories éligibles (restauration, hébergement, péages).

---

## 5. Structure des Données de Référence

- **Export MyUnisoft (`.csv`) :**  
  `Nom fichier` | `Nom d'origine` | `Type` | `Envoyé par` | `Date` | `Statut` | `Total HT` | `TVA` | `Total TTC`
- **Export Relevé CB (Google Sheet `gid=47503263`) :**  
  `Date` | `Libellé` *(contenant `FACT JJMMAA`)* | `Débit` | `commentaire 1..4`
- **Cache Local Drive (`config/drive_index.json`) :**  
  `id` | `name` | `folder` | `date_str` | `date_dt` | `client` | `scope` | `refac` | `link`