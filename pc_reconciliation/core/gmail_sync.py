import os
import base64
from datetime import timedelta
from googleapiclient.http import MediaFileUpload

def search_and_pull_gmail(gmail_srv, drive_srv, cb_item: dict, main_folder_id: str, temp_dir: str):
    if not cb_item["date_dt"]:
        return None

    d_min = (cb_item["date_dt"] - timedelta(days=4)).strftime("%Y/%m/%d")
    d_max = (cb_item["date_dt"] + timedelta(days=5)).strftime("%Y/%m/%d")
    m_comma = f"{cb_item['montant_float']:.2f}".replace(".", ",")
    m_dot = f"{cb_item['montant_float']:.2f}"

    query = f'after:{d_min} before:{d_max} ("{m_comma}" OR "{m_dot}")'
    res = gmail_srv.users().messages().list(userId="me", q=query, maxResults=5).execute()
    messages = res.get("messages", [])
    os.makedirs(temp_dir, exist_ok=True)

    base_target = (
        f"KEN_{cb_item['refac']}_{cb_item['client']}{cb_item['date_ymd']}"
        f"{cb_item['lieu']}_{cb_item['vendor']}{cb_item['montant_token']}"
    )

    for msg_meta in messages:
        msg = gmail_srv.users().messages().get(userId="me", id=msg_meta["id"]).execute()
        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        subj = headers.get("Subject", "Mail sans objet")
        sender = headers.get("From", "")

        stack = [msg.get("payload", {})]
        while stack:
            part = stack.pop()
            stack.extend(part.get("parts", []))
            filename = part.get("filename", "")
            if filename.lower().endswith(".pdf"):
                att_id = part.get("body", {}).get("attachmentId")
                if not att_id:
                    continue
                att = gmail_srv.users().messages().attachments().get(
                    userId="me", messageId=msg_meta["id"], id=att_id
                ).execute()
                file_data = base64.urlsafe_b64decode(att["data"].encode("UTF-8"))

                target_name = f"{base_target}.pdf"
                local_tmp = os.path.join(temp_dir, target_name)
                with open(local_tmp, "wb") as f:
                    f.write(file_data)

                media = MediaFileUpload(local_tmp, mimetype="application/pdf")
                meta = {"name": target_name, "parents": [main_folder_id]}
                uploaded = drive_srv.files().create(
                    body=meta, media_body=media, fields="id, name, webViewLink"
                ).execute()
                return {
                    "id": uploaded["id"],
                    "name": uploaded["name"],
                    "link": uploaded.get("webViewLink", f"https://drive.google.com/file/d/{uploaded['id']}/view"),
                    "subject": subj,
                    "sender": sender,
                    "orig_att": filename
                }
    return None

def delete_drive_file(drive_srv, file_id: str, log_fn):
    try:
        drive_srv.files().delete(fileId=file_id, supportsAllDrives=True).execute()
    except Exception as e:
        log_fn(f"⚠️ Suppression Drive ({file_id}) : {e}")