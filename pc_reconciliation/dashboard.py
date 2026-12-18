import os
import io
import json
import threading
import webbrowser
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from googleapiclient.http import MediaIoBaseDownload
from core.google_auth import get_google_services, load_json, save_json
from core.drive_scanner import extract_drive_id
from core.reconciler import (
    preload_initial_state,
    run_full_reconciliation,
    reject_gmail_item,
    rescan_drive_only,
    save_manual_decision,
)

SETTINGS_PATH = "config/settings.json"
REF_DATA_PATH = "config/ref_data.json"
FOLDERS_PATH = "config/folders.json"
PLATFORMS_PATH = "config/platforms.json"

SETTINGS = load_json(SETTINGS_PATH)
REF_DATA = load_json(REF_DATA_PATH)

FOLDERS_LIST = load_json(FOLDERS_PATH, [
    {"id": SETTINGS["main_drive_folder_id"], "label": "Principal (frais_hub_2026)", "enabled": True, "is_main": True}
])
PLATFORMS_CFG = load_json(PLATFORMS_PATH, {})

APP_STATE = {
    "running": False,
    "logs": [],
    "folders": FOLDERS_LIST,
    "platforms": PLATFORMS_CFG,
    "results": {
        "cb_items": [],
        "gmail_review": [],
        "to_unisoft": [],
        "all_drive": [],
        "stats": {"drive_total": 0, "cb_missing": 0, "gmail_found": 0, "unisoft_todo": 0}
    }
}

def log(msg: str):
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line)
    APP_STATE["logs"].append(line)

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-type", "text/html; charset=utf-8")
            self.end_headers()
            with open("web/index.html", "rb") as f:
                self.wfile.write(f.read())
        elif self.path == "/api/state":
            self.send_response(200)
            self.send_header("Content-type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps(APP_STATE, default=str).encode("utf-8"))
        elif self.path in ("/icon.png", "/favicon.ico"):
            icon_path = os.path.join("web", "icon.png")
            if os.path.exists(icon_path):
                with open(icon_path, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(204)
                self.end_headers()
        elif self.path.startswith("/api/drive/preview"):
            qs = parse_qs(urlparse(self.path).query)
            file_id = qs.get("id", [""])[0]
            if not file_id:
                self.send_response(400)
                self.end_headers()
                return
            try:
                drive_srv, _, _, _ = get_google_services()
                meta = drive_srv.files().get(
                    fileId=file_id, fields="mimeType, name", supportsAllDrives=True
                ).execute()
                mime = meta.get("mimeType", "application/pdf")

                buf = io.BytesIO()
                req = drive_srv.files().get_media(fileId=file_id, supportsAllDrives=True)
                downloader = MediaIoBaseDownload(buf, req)
                done = False
                while not done:
                    _, done = downloader.next_chunk()

                data = buf.getvalue()
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Disposition", "inline")
                self.end_headers()
                self.wfile.write(data)
            except Exception as e:
                log(f"⚠️ Erreur aperçu Drive ({file_id}) : {e}")
                self.send_response(500)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(str(e).encode("utf-8"))
            return

    def do_POST(self):
        content_len = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(content_len)) if content_len > 0 else {}

        if self.path == "/api/run":
            threading.Thread(
                target=run_full_reconciliation,
                args=(APP_STATE, SETTINGS, REF_DATA, log),
                daemon=True
            ).start()
        elif self.path == "/api/open-folder":
            staging = os.path.abspath(SETTINGS["local_staging_dir"])
            os.makedirs(staging, exist_ok=True)
            log(f"📂 Ouverture du dossier local : {staging}")
            try:
                # explorer.exe force l'ouverture d'une fenêtre visible sous Windows
                import subprocess
                subprocess.Popen(["explorer", staging])
            except Exception as e:
                log(f"⚠️ Impossible d'ouvrir l'explorateur : {e}")
        elif self.path == "/api/gmail/validate":
            for item in APP_STATE["results"]["gmail_review"]:
                if item["file_id"] == body.get("file_id"):
                    item["validated"] = True
        elif self.path == "/api/gmail/delete":
            reject_gmail_item(APP_STATE, SETTINGS, body.get("file_id"), body.get("row_id"), log)
        elif self.path == "/api/platforms/update":
            k = body.get("key")
            if k in APP_STATE["platforms"]:
                APP_STATE["platforms"][k]["login"] = body.get("login", "")
                APP_STATE["platforms"][k]["hint"] = body.get("hint", "")
                save_json(PLATFORMS_PATH, APP_STATE["platforms"])
        elif self.path == "/api/folders/add":
            fid = extract_drive_id(body.get("rawId", ""))
            label = body.get("label", "").strip() or fid
            if fid and not any(f["id"] == fid for f in APP_STATE["folders"]):
                APP_STATE["folders"].append({"id": fid, "label": label, "enabled": True, "is_main": False})
                save_json(FOLDERS_PATH, APP_STATE["folders"])
        elif self.path == "/api/folders/toggle":
            for f in APP_STATE["folders"]:
                if f["id"] == body.get("id"):
                    f["enabled"] = not f.get("enabled", True)
            save_json(FOLDERS_PATH, APP_STATE["folders"])
        elif self.path == "/api/folders/delete":
            APP_STATE["folders"] = [f for f in APP_STATE["folders"] if f["id"] != body.get("id") or f.get("is_main")]
            save_json(FOLDERS_PATH, APP_STATE["folders"])
        elif self.path == "/api/drive/rescan":
            log("🔄 Demande de rescan Drive reçue...")
            threading.Thread(
                target=rescan_drive_only,
                args=(APP_STATE, SETTINGS, REF_DATA, log),
                daemon=True
            ).start()
        elif self.path == "/api/settings/date-from":
            SETTINGS["date_from"] = body.get("date_from", "")
            save_json(SETTINGS_PATH, SETTINGS)
            log(f"📅 Filtre date de début mis à jour : {SETTINGS['date_from'] or 'Toutes'}")
        elif self.path == "/api/cb/decide":
            row_key = body.get("row_key")
            decision = body.get("decision")  # "VALIDATED" ou "REJECTED"
            file_id = body.get("file_id", "")
            save_manual_decision(row_key, {"status": decision, "file_id": file_id})
            # Mise à jour immédiate en mémoire pour un retour instantané
            for cb in APP_STATE["results"]["cb_items"]:
                if cb.get("row_key") == row_key:
                    if decision == "VALIDATED":
                        cb["status"] = "VALIDATED_MANUAL"
                        cb["detail"] = "Validé manuellement"
                        chosen = next((c for c in cb.get("candidates", []) if c["id"] == file_id), None)
                        if chosen:
                            cb["file_link"] = chosen["link"]
                            cb["file_id"] = chosen["id"]
                    else:
                        cb["status"] = "MISSING"
                        cb["detail"] = f"Rejeté manuellement -> À récupérer sur {cb['platform']}"
                        cb["file_link"] = ""
                        cb["file_id"] = ""

        self.send_response(200)
        self.send_header("Content-type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

    def log_message(self, format, *args):
        pass

if __name__ == "__main__":
    threading.Thread(
        target=preload_initial_state,
        args=(APP_STATE, SETTINGS, REF_DATA, log),
        daemon=True
    ).start()
    url = f"http://localhost:{SETTINGS['port']}"
    print(f"🌐 Interface Kenober Frais ouverte sur {url}")
    webbrowser.open(url)
    HTTPServer(("127.0.0.1", SETTINGS["port"]), Handler).serve_forever()