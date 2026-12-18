import os
import json
import threading
import webbrowser
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
from core.google_auth import load_json, save_json
from core.drive_scanner import extract_drive_id
from core.reconciler import preload_initial_state, run_full_reconciliation, reject_gmail_item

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
            staging = SETTINGS["local_staging_dir"]
            os.makedirs(staging, exist_ok=True)
            os.startfile(os.path.abspath(staging))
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