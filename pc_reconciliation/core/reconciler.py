import os
import re
import json
import shutil
from datetime import datetime, timedelta
import pandas as pd
from googleapiclient.http import MediaIoBaseDownload
from core.google_auth import clean_token, get_google_services, load_json, save_json
from core.gmail_sync import process_labeled_gmail_receipts, delete_drive_file

from core.drive_scanner import (
    fetch_all_drive_files,
    load_drive_index_cache,
    save_drive_index_cache,
)

MANUAL_PATH = "config/manual_decisions.json"

def load_manual_decisions() -> dict:
    return load_json(MANUAL_PATH, {})

def save_manual_decision(row_key: str, decision: dict):
    decisions = load_manual_decisions()
    decisions[row_key] = decision
    save_json(MANUAL_PATH, decisions)

def make_row_key(item: dict) -> str:
    """Clé stable pour identifier une dépense CB même si l'ordre du Sheet change."""
    return f"{item['date_ymd']}_{item['montant_token']}_{item['vendor']}"

def find_candidates_for_cb(df_drive, item: dict) -> list:
    """Retourne TOUS les justificatifs Drive candidats (±3 jours), triés par pertinence (montant exact d'abord)."""
    if df_drive.empty or not item["date_dt"]:
        return []
    valid_dates = df_drive[df_drive["date_dt"].notna()]
    diffs = (valid_dates["date_dt"] - item["date_dt"]).abs().dt.days
    near = valid_dates[diffs <= 3].copy()
    if near.empty:
        return []

    near["exact_amount"] = near["name"].str.contains(item["montant_token"], na=False)
    near["diff_days"] = (near["date_dt"] - item["date_dt"]).abs().dt.days
    # Priorité : montant exact > dossier client (annexe) > écart en jours le plus faible
    near["is_client_folder"] = ~near["folder"].str.contains("Principal", na=False)
    near = near.sort_values(by=["exact_amount", "is_client_folder", "diff_days"], ascending=[False, False, True])

    return near[["id", "name", "folder", "link", "date_str", "exact_amount"]].to_dict(orient="records")

def fetch_calendar_events_cache(cal_srv, min_dt: datetime, max_dt: datetime) -> list:
    try:
        res = cal_srv.events().list(
            calendarId="primary",
            timeMin=(min_dt - timedelta(days=2)).isoformat() + "Z",
            timeMax=(max_dt + timedelta(days=2)).isoformat() + "Z",
            singleEvents=True,
            maxResults=1000
        ).execute()
        events = []
        for ev in res.get("items", []):
            start_str = ev.get("start", {}).get("dateTime") or ev.get("start", {}).get("date")
            if start_str:
                events.append({
                    "date_dt": datetime.strptime(start_str[:10], "%Y-%m-%d"),
                    "summary": ev.get("summary", ""),
                    "location": ev.get("location", "")
                })
        return events
    except Exception:
        return []

def infer_from_calendar(cal_events: list, target_dt: datetime, ref_data: dict):
    if not target_dt or not cal_events:
        return None, None
    for ev in cal_events:
        if abs((ev["date_dt"] - target_dt).days) <= 1:
            ctx = clean_token(f"{ev['summary']} {ev['location']}")
            c = next((cl for cl in ref_data.get("clients", []) if cl in ctx), None)
            v = next((city for city in ref_data.get("cities", []) if city in ctx), None)
            if c or v:
                return c, v
    return None, None

def detect_platform_and_vendor(libelle: str, ref_data: dict):
    clean_lib = re.sub(r"^CB\s+", "", libelle.upper())
    clean_lib = re.sub(r"FACT\s+\d{6}.*$", "", clean_lib).strip()
    norm = clean_token(clean_lib)

    for rule in ref_data.get("vendor_rules", []):
        if any(k in norm for k in rule["keywords"]):
            return rule["platform"], rule["vendor"]

    words = [clean_token(w) for w in re.split(r"[\s*]+", clean_lib) if len(clean_token(w)) >= 3]
    return "AUTRES", (words[0][:10] if words else "FRAIS")

def fetch_cb_sheet(sheets_srv, settings: dict) -> pd.DataFrame:
    result = sheets_srv.spreadsheets().values().get(
        spreadsheetId=settings["spreadsheet_id"], range=settings["sheet_range"]
    ).execute()
    values = result.get("values", [])
    if not values:
        return pd.DataFrame()

    header_idx = 0
    for idx, row in enumerate(values):
        if any("Libell" in str(cell) for cell in row) and any("bit" in str(cell) for cell in row):
            header_idx = idx
            break

    headers = values[header_idx]
    data_rows = [row + [""] * (len(headers) - len(row)) for row in values[header_idx + 1:]]
    return pd.DataFrame(data_rows, columns=headers)

def load_myunisoft_csv(csv_path: str) -> set:
    if not os.path.exists(csv_path):
        return set()
    df = pd.read_csv(csv_path, sep=None, engine="python")
    known = set()
    for col in ["Nom fichier", "Nom d'origine"]:
        if col in df.columns:
            known.update(df[col].dropna().astype(str).str.strip().tolist())
    return known

def parse_cb_row(row, cal_events: list, ref_data: dict) -> dict:
    libelle = str(row.get("Libellé", "")).strip()
    debit_raw = str(row.get("Débit", "")).replace("€", "").replace(" ", "").replace("-", "").replace(",", ".").strip()
    if not debit_raw:
        return None
    try:
        montant_float = float(debit_raw)
    except ValueError:
        return None

    fact_match = re.search(r"FACT\s+(\d{2})(\d{2})(\d{2})", libelle)
    date_str = f"{fact_match.group(1)}/{fact_match.group(2)}/20{fact_match.group(3)}" if fact_match else str(row.get("Date", "")).strip()

    try:
        date_dt = datetime.strptime(date_str[:10], "%d/%m/%Y")
    except ValueError:
        date_dt = None

    comments = [str(row.get(f"commentaire {i}", "")).strip() for i in range(1, 5)
                if str(row.get(f"commentaire {i}", "")).strip() not in ["", "nan", "None"]]
    full_comment = " ".join(comments).lower()
    is_perso = "perso" in full_comment
    platform_key, vendor = detect_platform_and_vendor(libelle, ref_data)

    cities = ref_data.get("cities", [])
    clients = ref_data.get("clients", [])
    structure_plats = ref_data.get("structure_platforms", [])

    client, lieu = None, None
    for c in comments:
        cleaned = clean_token(c)
        if not cleaned or cleaned in ["PERSO", "NONREFAC", "REFAC"]:
            continue
        if cleaned in cities:
            lieu = cleaned
        elif cleaned in clients:
            client = cleaned
        elif not client and len(cleaned) >= 3 and cleaned not in ["TRAIN", "TAXI", "MODIFTRAIN"]:
            client = cleaned

    cal_client, cal_city = infer_from_calendar(cal_events, date_dt, ref_data)
    if not client and cal_client:
        client = cal_client
    if not lieu:
        norm_lib = clean_token(libelle)
        lieu = next((city for city in cities if city in norm_lib), None) or cal_city or "FRANCE"

    is_nonrefac = ("non refac" in full_comment or "nonrefac" in full_comment or platform_key in structure_plats)
    if not client:
        client = "STRUCTURE" if platform_key in structure_plats else "MISSION"

    return {
        "date_dt": date_dt,
        "date_aff": date_dt.strftime("%d/%m/%Y") if date_dt else date_str,
        "date_ymd": date_dt.strftime("%Y%m%d") if date_dt else "00000000",
        "libelle": libelle,
        "montant_float": montant_float,
        "montant_aff": f"{montant_float:.2f}".replace(".", ","),
        "montant_token": f"{montant_float:.2f}".replace(".", "EUR"),
        "platform": platform_key,
        "vendor": vendor,
        "is_perso": is_perso,
        "refac": "NONREFAC" if is_nonrefac else "REFAC",
        "client": client,
        "lieu": lieu,
    }

def safe_clear_staging_dir(staging_dir: str, log_fn):
    """Vide le sas MyUnisoft fichier par fichier pour éviter WinError 5 si l'Explorateur Windows est ouvert."""
    os.makedirs(staging_dir, exist_ok=True)
    for existing in os.listdir(staging_dir):
        fpath = os.path.join(staging_dir, existing)
        try:
            os.chmod(fpath, 0o777)
            if os.path.isfile(fpath):
                os.remove(fpath)
        except PermissionError:
            log_fn(f"⚠️ Fichier verrouillé ignoré dans le sas : {existing}")

def preload_initial_state(app_state: dict, settings: dict, ref_data: dict, log_fn):
    """Charge instantanément depuis config/drive_index.json (zéro appel Drive si le cache existe)."""
    try:
        log_fn("⚡ Chargement rapide du tableau récapitulatif...")
        df_drive = load_drive_index_cache()

        if df_drive.empty:
            log_fn("ℹ️ Cache vide : premier scan Drive en cours...")
            drive_srv, _, sheets_srv, cal_srv = get_google_services()
            df_drive = fetch_all_drive_files(drive_srv, app_state["folders"], settings, ref_data, log_fn)
            save_drive_index_cache(df_drive)
        else:
            _, _, sheets_srv, cal_srv = get_google_services()
            log_fn(f"📁 Cache local chargé : {len(df_drive)} justificatifs.")

        df_cb_raw = fetch_cb_sheet(sheets_srv, settings)
        cal_events = fetch_calendar_events_cache(
            cal_srv, datetime.now() - timedelta(days=365), datetime.now() + timedelta(days=30)
        )

        cb_list = []
        missing_count = 0
        date_from_str = settings.get("date_from", "")
        date_from_dt = datetime.strptime(date_from_str, "%Y-%m-%d") if date_from_str else None
        manual_decisions = load_manual_decisions()

        for idx, raw_row in df_cb_raw.iterrows():
            item = parse_cb_row(raw_row, cal_events, ref_data)
            if not item or item["is_perso"]:
                continue
            # Filtre date de début -> aujourd'hui
            if date_from_dt and item["date_dt"] and item["date_dt"] < date_from_dt:
                continue

            r_key = make_row_key(item)
            candidates = find_candidates_for_cb(df_drive, item)
            manual = manual_decisions.get(r_key, {})

            # Détermination du statut réel
            if manual.get("status") == "VALIDATED":
                status = "VALIDATED_MANUAL"
                chosen = next((c for c in candidates if c["id"] == manual.get("file_id")), candidates[0] if candidates else None)
                detail = "Validé manuellement"
            elif manual.get("status") == "REJECTED":
                status = "MISSING"
                chosen = None
                detail = "Rejeté manuellement -> À trouver"
            elif len(candidates) > 1:
                status = "DUPLICATE"
                chosen = candidates[0]
                detail = f"{len(candidates)} fichiers possibles (choisir)"
            elif len(candidates) == 1:
                chosen = candidates[0]
                status = "OK_DRIVE" if chosen["exact_amount"] else "CHECK_MATCH"
                detail = f"[{chosen['folder']}]" + ("" if chosen["exact_amount"] else " (montant à vérifier)")
            else:
                chosen = None
                status = "MISSING"
                detail = f"À récupérer sur {item['platform']}"

            cb_list.append({
                "row_id": f"cb_{idx}",
                "row_key": r_key,
                "date": item["date_aff"],
                "libelle": f"{item['vendor']} ({item['libelle']})",
                "raw_libelle": item["libelle"],
                "montant": item["montant_aff"],
                "platform": item["platform"],
                "client": f"{item['client']} • {item['lieu']}",
                "status": status,
                "detail": detail,
                "file_link": chosen["link"] if chosen else "",
                "file_id": chosen["id"] if chosen else "",
                "candidates": candidates,
            })

        all_drive_clean = (
            df_drive[["id", "name", "folder", "date_str", "client", "scope", "refac", "link"]].to_dict(orient="records")
            if not df_drive.empty else []
        )
        app_state["results"]["cb_items"] = cb_list
        app_state["results"]["all_drive"] = all_drive_clean
        app_state["results"]["stats"] = {
            "drive_total": len(all_drive_clean),
            "cb_missing": missing_count,
            "gmail_found": 0,
            "unisoft_todo": 0,
        }
        log_fn(f"✅ Tableau prêt : {len(cb_list)} dépenses CB ({missing_count} à justifier).")
    except Exception as e:
        log_fn(f"⚠️ Préchargement : {e}")


def rescan_drive_only(app_state: dict, settings: dict, ref_data: dict, log_fn):
    """Force une relecture complète des dossiers Drive et met à jour config/drive_index.json."""
    if app_state["running"]:
        return
    app_state["running"] = True
    try:
        log_fn("🔄 Rescan complet des dossiers Drive...")
        drive_srv, _, _, _ = get_google_services()
        df_drive = fetch_all_drive_files(drive_srv, app_state["folders"], settings, ref_data, log_fn)
        save_drive_index_cache(df_drive)

        all_drive_clean = (
            df_drive[["id", "name", "folder", "date_str", "client", "scope", "refac", "link"]].to_dict(orient="records")
            if not df_drive.empty else []
        )
        app_state["results"]["all_drive"] = all_drive_clean
        app_state["results"]["stats"]["drive_total"] = len(all_drive_clean)
        log_fn(f"✅ Index Drive mis à jour ({len(all_drive_clean)} fichiers).")
    except Exception as e:
        log_fn(f"💥 Erreur rescan Drive : {e}")
    finally:
        app_state["running"] = False

def run_full_reconciliation(app_state: dict, settings: dict, ref_data: dict, log_fn):
    if app_state["running"]:
        return
    app_state["running"] = True
    app_state["logs"] = []
    app_state["results"]["gmail_review"] = []
    temp_dir = settings["temp_gmail_dir"]
    staging_dir = settings["local_staging_dir"]

    try:
        drive_srv, gmail_srv, sheets_srv, cal_srv = get_google_services()

        # 1. Aspiration ciblée des emails labellisés (A TRAITER / PDF)
        gmail_imported = process_labeled_gmail_receipts(gmail_srv, drive_srv, settings, ref_data, log_fn)
        app_state["results"]["gmail_review"] = gmail_imported
        app_state["results"]["stats"]["gmail_found"] = len(gmail_imported)

        # 2. Scan Drive complet + sauvegarde du cache local
        df_drive = fetch_all_drive_files(drive_srv, app_state["folders"], settings, ref_data, log_fn)
        save_drive_index_cache(df_drive)

        # 3. Lecture Sheet CB, MyUnisoft CSV, Agenda & Décisions manuelles
        df_cb_raw = fetch_cb_sheet(sheets_srv, settings)
        unisoft_files = load_myunisoft_csv(settings["myunisoft_csv_path"])
        cal_events = fetch_calendar_events_cache(
            cal_srv, datetime.now() - timedelta(days=365), datetime.now() + timedelta(days=30)
        )
        manual_decisions = load_manual_decisions()

        date_from_str = settings.get("date_from", "")
        date_from_dt = datetime.strptime(date_from_str, "%Y-%m-%d") if date_from_str else None

        app_state["results"]["stats"] = {
            "drive_total": len(df_drive),
            "cb_missing": 0,
            "gmail_found": len(gmail_imported),
            "unisoft_todo": 0,
        }
        cb_list = []
        missing_count = 0

        for idx, raw_row in df_cb_raw.iterrows():
            item = parse_cb_row(raw_row, cal_events, ref_data)
            if not item or item["is_perso"]:
                continue
            if date_from_dt and item["date_dt"] and item["date_dt"] < date_from_dt:
                continue

            r_key = make_row_key(item)
            candidates = find_candidates_for_cb(df_drive, item)
            manual = manual_decisions.get(r_key, {})

            if manual.get("status") == "VALIDATED":
                status = "VALIDATED_MANUAL"
                chosen = next((c for c in candidates if c["id"] == manual.get("file_id")), candidates[0] if candidates else None)
                detail = "Validé manuellement"
            elif manual.get("status") == "REJECTED":
                status = "MISSING"
                chosen = None
                detail = f"Rejeté -> À récupérer sur {item['platform']}"
                missing_count += 1
            elif len(candidates) > 1:
                status = "DUPLICATE"
                chosen = candidates[0]
                detail = f"{len(candidates)} fichiers possibles (choisir)"
            elif len(candidates) == 1:
                chosen = candidates[0]
                status = "OK_DRIVE" if chosen["exact_amount"] else "CHECK_MATCH"
                detail = f"[{chosen['folder']}]" + ("" if chosen["exact_amount"] else " (montant à vérifier)")
            else:
                chosen = None
                status = "MISSING"
                detail = f"À récupérer sur {item['platform']}"
                missing_count += 1

            cb_list.append({
                "row_id": f"cb_{idx}",
                "row_key": r_key,
                "date": item["date_aff"],
                "libelle": f"{item['vendor']} ({item['libelle']})",
                "raw_libelle": item["libelle"],
                "montant": item["montant_aff"],
                "platform": item["platform"],
                "client": f"{item['client']} • {item['lieu']}",
                "status": status,
                "detail": detail,
                "file_link": chosen["link"] if chosen else "",
                "file_id": chosen["id"] if chosen else "",
                "candidates": candidates,
            })

        app_state["results"]["cb_items"] = cb_list
        app_state["results"]["stats"]["cb_missing"] = missing_count

        # 4. Préparation du sas MyUnisoft sans WinError 5
        safe_clear_staging_dir(staging_dir, log_fn)
        to_unisoft_list = []
        used_names = set()

        for _, f_row in df_drive.iterrows():
            if f_row["scope"] != "KEN" or f_row["name"] in unisoft_files:
                continue
            safe_name = f_row["name"]
            if safe_name in used_names:
                base, ext = os.path.splitext(safe_name)
                safe_name = f"{base}_{f_row['id'][:4]}{ext}"
            used_names.add(safe_name)

            to_unisoft_list.append({
                "file_id": f_row["id"],
                "target_name": safe_name,
                "folder": f_row["folder"],
                "client": f_row["client"],
                "date": f_row["date_str"],
                "link": f_row["link"]
            })

            req = drive_srv.files().get_media(fileId=f_row["id"])
            dest = os.path.join(staging_dir, safe_name)
            with open(dest, "wb") as fh:
                downloader = MediaIoBaseDownload(fh, req)
                done = False
                while not done:
                    _, done = downloader.next_chunk()

        app_state["results"]["to_unisoft"] = to_unisoft_list
        app_state["results"]["all_drive"] = (
            df_drive[["id", "name", "folder", "date_str", "client", "scope", "refac", "link"]].to_dict(orient="records")
            if not df_drive.empty else []
        )
        app_state["results"]["stats"]["unisoft_todo"] = len(to_unisoft_list)
        log_fn(f"🏁 Terminé : {len(to_unisoft_list)} fichier(s) prêts dans './{staging_dir}/'.")

    except Exception as e:
        log_fn(f"💥 ERREUR : {str(e)}")
    finally:
        if os.path.exists(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)
            log_fn("🧹 Dossier temporaire temp_gmail_pdfs supprimé.")
        app_state["running"] = False
def reject_gmail_item(app_state: dict, settings: dict, file_id: str, row_id: str, log_fn):
    drive_srv, _, _, _ = get_google_services()
    delete_drive_file(drive_srv, file_id, log_fn)

    removed_name = None
    new_review = []
    for item in app_state["results"]["gmail_review"]:
        if item["file_id"] == file_id:
            removed_name = item["file_name"]
        else:
            new_review.append(item)
    app_state["results"]["gmail_review"] = new_review

    if removed_name:
        local_path = os.path.join(settings["local_staging_dir"], removed_name)
        if os.path.exists(local_path):
            try:
                os.remove(local_path)
            except PermissionError:
                pass

    app_state["results"]["to_unisoft"] = [f for f in app_state["results"]["to_unisoft"] if f["file_id"] != file_id]
    app_state["results"]["all_drive"] = [f for f in app_state["results"]["all_drive"] if f["id"] != file_id]

    for cb in app_state["results"]["cb_items"]:
        if cb["row_id"] == row_id or cb["file_id"] == file_id:
            cb["status"] = "MISSING"
            cb["detail"] = f"Rejeté -> À récupérer sur {cb['platform']}"
            cb["file_link"] = ""
            cb["file_id"] = ""

    app_state["results"]["stats"]["gmail_found"] = max(0, app_state["results"]["stats"]["gmail_found"] - 1)
    app_state["results"]["stats"]["drive_total"] = max(0, app_state["results"]["stats"]["drive_total"] - 1)
    app_state["results"]["stats"]["cb_missing"] += 1
    app_state["results"]["stats"]["unisoft_todo"] = len(app_state["results"]["to_unisoft"])
    df_cache = load_drive_index_cache()
    if not df_cache.empty:
        save_drive_index_cache(df_cache[df_cache["id"] != file_id])
    log_fn(f"🗑️ Reçu Gmail rejeté et supprimé : {removed_name or file_id}")