import re
from datetime import datetime
import pandas as pd
from core.google_auth import clean_token
import os
import json
import pandas as pd

CACHE_PATH = "config/drive_index.json"

def load_drive_index_cache() -> pd.DataFrame:
    if not os.path.exists(CACHE_PATH):
        return pd.DataFrame()
    with open(CACHE_PATH, "r", encoding="utf-8") as f:
        rows = json.load(f)
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    if "date_dt" in df.columns:
        df["date_dt"] = pd.to_datetime(df["date_dt"], errors="coerce")
    return df

def save_drive_index_cache(df: pd.DataFrame):
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    export_df = df.copy()
    if "date_dt" in export_df.columns:
        export_df["date_dt"] = export_df["date_dt"].apply(
            lambda d: d.strftime("%Y-%m-%d") if pd.notna(d) else None
        )
    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(export_df.to_dict(orient="records"), f, indent=2, ensure_ascii=False)
        
def extract_drive_id(raw_input: str) -> str:
    m = re.search(r"/folders/([a-zA-Z0-9_-]+)", raw_input)
    if m:
        return m.group(1)
    m_id = re.search(r"[?&]id=([a-zA-Z0-9_-]+)", raw_input)
    if m_id:
        return m_id.group(1)
    return raw_input.strip()

def extract_date_from_text(text: str):
    m1 = re.search(r"(202\d)[-_/]?(\d{2})[-_/]?(\d{2})", text)
    if m1:
        try:
            return datetime(int(m1.group(1)), int(m1.group(2)), int(m1.group(3)))
        except ValueError:
            pass
    m2 = re.search(r"(\d{2})[-_/.](\d{2})[-_/.](202\d)", text)
    if m2:
        try:
            return datetime(int(m2.group(3)), int(m2.group(2)), int(m2.group(1)))
        except ValueError:
            pass
    return None

def parse_contextual_metadata(filename: str, path_parts: list, root_label: str, known_cities: list) -> dict:
    pattern = re.compile(r"^(KEN|LJ)_?(REFAC|NONREFAC)_?([A-Z0-9]+?)(\d{8})([A-Z0-9]*).*\.([a-zA-Z0-9]+)$")
    m = pattern.match(filename)
    full_context = " ".join(path_parts + [filename])

    if m:
        return {
            "scope": m.group(1),
            "refac": m.group(2),
            "client": m.group(3),
            "date_dt": datetime.strptime(m.group(4), "%Y%m%d"),
            "lieu": m.group(5) or "FRANCE",
        }

    date_dt = extract_date_from_text(filename)
    if not date_dt:
        for part in reversed(path_parts):
            date_dt = extract_date_from_text(part)
            if date_dt:
                break

    client = clean_token(root_label.replace("Client_", "").replace("CLIENT_", "")) or "CLIENT"
    norm_ctx = clean_token(full_context)
    lieu = next((city for city in known_cities if city in norm_ctx), "FRANCE")

    return {"scope": "KEN", "refac": "REFAC", "client": client, "date_dt": date_dt, "lieu": lieu}

def scan_folder_recursive(drive_srv, folder_id: str, path_parts: list, root_label: str,
                          collected: list, settings: dict, ref_data: dict, depth: int = 0):
    if depth > 4:
        return
    query = f"'{folder_id}' in parents and trashed = false"
    res = drive_srv.files().list(
        q=query, pageSize=500,
        fields="files(id, name, mimeType, webViewLink)",
        supportsAllDrives=True, includeItemsFromAllDrives=True
    ).execute()

    items = res.get("files", [])
    subfolders = [it for it in items if it["mimeType"] == "application/vnd.google-apps.folder"]
    files = [it for it in items if it["mimeType"] != "application/vnd.google-apps.folder"]

    for f in files:
        meta = parse_contextual_metadata(f["name"], path_parts, root_label, ref_data.get("cities", []))
        collected.append({
            "id": f["id"],
            "name": f["name"],
            "folder": " / ".join(path_parts),
            "link": f.get("webViewLink", f"https://drive.google.com/file/d/{f['id']}/view"),
            "scope": meta["scope"],
            "refac": meta["refac"],
            "client": meta["client"],
            "date_dt": meta["date_dt"],
            "date_str": meta["date_dt"].strftime("%d/%m/%Y") if meta["date_dt"] else "Inconnue",
            "lieu": meta["lieu"],
        })

    kw_list = settings.get("intervenant_keywords", ["LAURENT", "LOLO"])
    laurent_folders = [
        sf for sf in subfolders
        if any(kw in clean_token(sf["name"]) for kw in kw_list)
    ]
    for sf in (laurent_folders if laurent_folders else subfolders):
        scan_folder_recursive(drive_srv, sf["id"], path_parts + [sf["name"]], root_label,
                              collected, settings, ref_data, depth + 1)

def fetch_all_drive_files(drive_srv, folders_list: list, settings: dict, ref_data: dict, log_fn) -> pd.DataFrame:
    collected = []
    for folder_cfg in [f for f in folders_list if f.get("enabled", True)]:
        fid, label = folder_cfg["id"], folder_cfg["label"]
        if not fid or fid.startswith("VOTRE_ID"):
            continue
        try:
            scan_folder_recursive(drive_srv, fid, [label], label, collected, settings, ref_data)
        except Exception as e:
            log_fn(f"⚠️ Erreur sur '{label}' : {e}")
    return pd.DataFrame(collected)