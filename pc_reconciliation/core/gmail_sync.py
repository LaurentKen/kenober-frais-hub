import os
import re
import base64
from datetime import datetime
from googleapiclient.http import MediaFileUpload
from core.google_auth import clean_token

def get_label_id(gmail_srv, label_name: str):
    """Récupère l'ID interne Gmail d'un libellé à partir de son nom."""
    res = gmail_srv.users().labels().list(userId="me").execute()
    for lbl in res.get("labels", []):
        if lbl["name"].lower() == label_name.lower():
            return lbl["id"]
    return None

def extract_sncf_pnr(text: str):
    """Extrait la référence dossier SNCF (6 lettres majuscules) en évitant les faux positifs."""
    if not text:
        return None
    target = re.search(r"(?:référence|reference|dossier|voyage|pnr)[^\w]*([A-Z]{6})\b", text, re.IGNORECASE)
    if target:
        return target.group(1).upper()

    exclusions = {"BILLET", "TICKET", "RETOUR", "DEPART", "FRANCE", "VOYAGE", "RESERV", "CLIENT", "NUMERO", "DETAIL", "PAYANT"}
    for word in re.findall(r"\b([A-Z]{6})\b", text):
        if word not in exclusions:
            return word
    return None

def extract_provider_and_pnr(sender: str, subject: str, body: str, ref_data: dict):
    """Identifie le fournisseur (et le PNR si SNCF) depuis l'expéditeur et l'objet."""
    text = f"{sender} {subject}".upper()
    norm = clean_token(text)

    if "SNCF" in norm:
        pnr = extract_sncf_pnr(f"{subject} {body}")
        return (f"SNCF{pnr}" if pnr else "SNCF"), "SNCF"

    for rule in ref_data.get("vendor_rules", []):
        if any(k in norm for k in rule["keywords"]):
            return rule["vendor"], rule["platform"]

    raw_sender = sender.split("<")[0].replace('"', "").strip()
    return clean_token(raw_sender)[:10] or "FRAIS", "AUTRES"

def extract_date_from_email(subject: str, body: str, fallback_dt: datetime) -> str:
    """Extrait la date réelle (format YYYYMMDD) depuis le sujet SNCF ou une date FR."""
    m_sncf = re.search(r"\b(20\d{2})(\d{2})(\d{2})\b", subject)
    if m_sncf:
        return f"{m_sncf.group(1)}{m_sncf.group(2)}{m_sncf.group(3)}"

    m_fr = re.search(r"\b(\d{1,2})[\/\-\.](\d{1,2})[\/\-\.](20\d{2})\b", f"{subject} {body}")
    if m_fr:
        return f"{m_fr.group(3)}{m_fr.group(2).zfill(2)}{m_fr.group(1).zfill(2)}"

    return fallback_dt.strftime("%Y%m%d")

def extract_amount_from_text(text: str) -> str:
    """Extrait le montant TTC et le formate en XXEURXX."""
    m = re.search(r"(?:Total|Montant|Prix|Payer|TTC)[^\d]{0,20}(\d+[.,]\d{2})\s*(?:€|EUR|euros)?", text, re.IGNORECASE)
    if m:
        val = float(m.group(1).replace(",", "."))
        return f"{val:.2f}".replace(".", "EUR")
    return ""

 def process_labeled_gmail_receipts(gmail_srv, drive_srv, settings: dict, ref_data: dict, log_fn) -> list:
    label_names = settings.get("gmail_labels", ["A TRAITER", "PDF"])
    subject_tags = [t.upper() for t in settings.get("gmail_subject_tags", ["[FRAIS]", "[FRIAS]"])]
    main_folder_id = settings["main_drive_folder_id"]
    temp_dir = settings["temp_gmail_dir"]
    os.makedirs(temp_dir, exist_ok=True)
    structure_plats = ref_data.get("structure_platforms", [])
    imported = []
    seen_msg_ids = set()

    for label_name in label_names:
        label_id = get_label_id(gmail_srv, label_name)
        if not label_id:
            continue

        res = gmail_srv.users().messages().list(userId="me", q=f'label:"{label_name}"', maxResults=40).execute()
        for msg_meta in res.get("messages", []):
            msg_id = msg_meta["id"]
            if msg_id in seen_msg_ids:
                continue
            seen_msg_ids.add(msg_id)

            msg = gmail_srv.users().messages().get(userId="me", id=msg_id, format="full").execute()
            headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
            subject = headers.get("subject", "Mail sans objet")
            sender = headers.get("from", "")
            internal_dt = datetime.fromtimestamp(int(msg.get("internalDate", 0)) / 1000.0)

            # Détection des métadonnées déjà structurées dans le sujet ([FRAIS] | DATE | PROVIDER | MONTANT | ...)
            date_ymd, vendor_token, amt_token, plat_key = None, None, "", "AUTRES"
            if any(tag in subject.upper() for tag in subject_tags) and "|" in subject:
                parts = [p.strip() for p in subject.split("|")]
                if len(parts) >= 4:
                    raw_d = parts[1].replace("-", "")
                    if len(raw_d) == 8 and raw_d.isdigit():
                        date_ymd = raw_d
                    vendor_token = clean_token(parts[2])[:12] or "FRAIS"
                    raw_amt = parts[3].replace(",", ".").replace("€", "").strip()
                    try:
                        val = float(raw_amt)
                        if val > 0:
                            amt_token = f"{val:.2f}".replace(".", "EUR")
                    except ValueError:
                        pass

            # Extraction du corps et des PJ PDF (> 20 Ko)
            plain_body, html_body, pdf_parts = "", "", []
            stack = [msg.get("payload", {})]
            while stack:
                part = stack.pop()
                stack.extend(part.get("parts", []))
                mime = part.get("mimeType", "")
                fname = part.get("filename", "")
                body_data = part.get("body", {}).get("data")
                if fname.lower().endswith(".pdf") and part.get("body", {}).get("size", 0) > 20480:
                    pdf_parts.append(part)
                elif mime == "text/plain" and body_data and not plain_body:
                    plain_body = base64.urlsafe_b64decode(body_data).decode("utf-8", errors="ignore")
                elif mime == "text/html" and body_data and not html_body:
                    html_body = base64.urlsafe_b64decode(body_data).decode("utf-8", errors="ignore")

            # Complète ce qui manque avec votre dictionnaire ref_data
            if not vendor_token:
                vendor_token, plat_key = extract_provider_and_pnr(sender, subject, plain_body, ref_data)
            if not date_ymd:
                date_ymd = extract_date_from_email(subject, plain_body, internal_dt)
            if not amt_token:
                amt_token = extract_amount_from_text(f"{subject} {plain_body}")

            refac = "NONREFAC" if plat_key in structure_plats else "REFAC"
            client = "STRUCTURE" if plat_key in structure_plats else "MISSION"
            base_name = f"KEN_{refac}_{client}{date_ymd}FRANCE_{vendor_token}{amt_token}"

            uploaded_info, orig_att_name = None, "Corps email (HTML)"
            if pdf_parts:
                part = pdf_parts[0]
                att_id = part["body"].get("attachmentId")
                if att_id:
                    att = gmail_srv.users().messages().attachments().get(
                        userId="me", messageId=msg_id, id=att_id
                    ).execute()
                    file_data = base64.urlsafe_b64decode(att["data"].encode("UTF-8"))
                    target_name = f"{base_name}.pdf"
                    local_tmp = os.path.join(temp_dir, target_name)
                    with open(local_tmp, "wb") as f:
                        f.write(file_data)
                    media = MediaFileUpload(local_tmp, mimetype="application/pdf")
                    uploaded_info = drive_srv.files().create(
                        body={"name": target_name, "parents": [main_folder_id]},
                        media_body=media, fields="id, name, webViewLink"
                    ).execute()
                    orig_att_name = part.get("filename", "piece_jointe.pdf")
            elif html_body:
                target_name = f"{base_name}_RECUMAIL.html"
                local_tmp = os.path.join(temp_dir, target_name)
                with open(local_tmp, "w", encoding="utf-8") as f:
                    f.write(html_body)
                media = MediaFileUpload(local_tmp, mimetype="text/html")
                uploaded_info = drive_srv.files().create(
                    body={"name": target_name, "parents": [main_folder_id]},
                    media_body=media, fields="id, name, webViewLink"
                ).execute()

            if uploaded_info:
                imported.append({
                    "file_id": uploaded_info["id"],
                    "file_name": uploaded_info["name"],
                    "file_link": uploaded_info.get("webViewLink", f"https://drive.google.com/file/d/{uploaded_info['id']}/view"),
                    "cb_date": f"{date_ymd[6:8]}/{date_ymd[4:6]}/{date_ymd[0:4]}",
                    "cb_libelle": f"{vendor_token} ({subject[:40]})",
                    "cb_montant": amt_token.replace("EUR", ",") if amt_token else "À vérifier",
                    "mail_subject": subject,
                    "orig_att": orig_att_name,
                    "validated": False
                })
                log_fn(f"📧 Importé ({label_name}) -> {uploaded_info['name']}")

            gmail_srv.users().messages().modify(
                userId="me", id=msg_id, body={"removeLabelIds": [label_id]}
            ).execute()

    return imported

def delete_drive_file(drive_srv, file_id: str, log_fn):
    try:
        drive_srv.files().delete(fileId=file_id, supportsAllDrives=True).execute()
    except Exception as e:
        log_fn(f"⚠️ Suppression Drive ({file_id}) : {e}")   