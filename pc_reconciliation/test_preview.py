import io
import traceback
from http.server import HTTPServer, BaseHTTPRequestHandler
from googleapiclient.http import MediaIoBaseDownload
from core.google_auth import get_google_services, load_json

# Charge le cache et sélectionne le premier PDF ou image
cache = load_json("config/drive_index.json", [])
pdf_or_img = [f for f in cache if f.get("name", "").lower().endswith((".pdf", ".jpg", ".jpeg", ".png"))]
TEST_FILE = pdf_or_img[0] if pdf_or_img else (cache[0] if cache else None)

TEST_FILE_ID = TEST_FILE["id"] if TEST_FILE else ""
TEST_FILE_NAME = TEST_FILE["name"] if TEST_FILE else "Aucun fichier trouvé dans drive_index.json"

drive_srv, _, _, _ = get_google_services()

class TestHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return

        if self.path == "/preview":
            try:
                if not TEST_FILE_ID:
                    raise ValueError("TEST_FILE_ID est vide : vérifiez config/drive_index.json")

                meta = drive_srv.files().get(
                    fileId=TEST_FILE_ID, fields="mimeType, name", supportsAllDrives=True
                ).execute()
                mime = meta.get("mimeType", "application/pdf")
                print(f"📥 Téléchargement pour aperçu : {meta.get('name')} ({mime})")

                buf = io.BytesIO()
                req = drive_srv.files().get_media(fileId=TEST_FILE_ID, supportsAllDrives=True)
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
            except Exception:
                err = traceback.format_exc()
                print("❌ ERREUR /preview :\n" + err)
                self.send_response(500)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(err.encode("utf-8"))
            return

        # Page principale de test
        html = f"""<!DOCTYPE html>
        <html lang="fr"><body style="font-family:sans-serif; padding:20px; background:#0f172a; color:white;">
          <h3>Test aperçu proxy : {TEST_FILE_NAME}</h3>
          <p style="font-size:12px; color:#94a3b8;">ID : {TEST_FILE_ID or 'VIDE'}</p>
          <iframe src="/preview" style="width:100%; height:80vh; border:2px solid #FFCC00; border-radius:8px; background:white;"></iframe>
        </body></html>""".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(html)

print(f"🧪 Test prêt sur http://localhost:8766 (fichier : {TEST_FILE_NAME} | ID : {TEST_FILE_ID})")
HTTPServer(("127.0.0.1", 8766), TestHandler).serve_forever()