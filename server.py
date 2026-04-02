#!/usr/bin/env python3
"""
OACA CMM Assessment Server — Cloud-aware
=========================================
Détecte automatiquement le backend de stockage disponible :

  1. GCP Cloud Storage  → STORAGE_BACKEND=gcs   + GCS_BUCKET=mon-bucket
  2. Azure Blob Storage → STORAGE_BACKEND=azure  + AZURE_CONN_STR=... + AZURE_CONTAINER=...
  3. Fichier local      → fallback automatique

Lancement local          : python server.py
Lancement GCP Cloud Run  : variable GCS_BUCKET + STORAGE_BACKEND=gcs
Lancement Azure Container: variables STORAGE_BACKEND=azure, AZURE_CONN_STR, AZURE_CONTAINER
Port                     : 8080 (variable PORT)
"""

import http.server, json, os, shutil, sys
from datetime import datetime

PORT      = int(os.environ.get("PORT", 8080))
BACKEND   = os.environ.get("STORAGE_BACKEND", "local").lower()
DATA_KEY  = os.environ.get("CMM_DATA_KEY", "cmm_data.json")
LOCAL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), DATA_KEY)
HTML_PATH  = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
EMPTY_DB   = {"clients": {}, "version": "1.0"}

# ── LOCAL ──────────────────────────────────────────────────
def _local_load():
    if os.path.exists(LOCAL_PATH):
        with open(LOCAL_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return dict(EMPTY_DB)

def _local_save(data):
    if os.path.exists(LOCAL_PATH):
        ts  = datetime.now().strftime("%Y%m%d_%H%M%S")
        bak = LOCAL_PATH.replace(".json", f"_bak_{ts}.json")
        shutil.copy2(LOCAL_PATH, bak)
        folder = os.path.dirname(LOCAL_PATH) or "."
        baks = sorted(f for f in os.listdir(folder) if "_bak_" in f and f.endswith(".json"))
        for old in baks[:-5]:
            try: os.remove(os.path.join(folder, old))
            except: pass
    with open(LOCAL_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

# ── GCP CLOUD STORAGE ─────────────────────────────────────
def _gcs_load():
    try:
        from google.cloud import storage as gcs
        bucket_name = os.environ["GCS_BUCKET"]
        client = gcs.Client()
        blob   = client.bucket(bucket_name).blob(DATA_KEY)
        return json.loads(blob.download_as_text(encoding="utf-8")) if blob.exists() else dict(EMPTY_DB)
    except ImportError:
        print("[WARN] google-cloud-storage non installé — fallback local"); return _local_load()
    except Exception as e:
        print(f"[ERROR] GCS load: {e}"); return _local_load()

def _gcs_save(data):
    try:
        from google.cloud import storage as gcs
        bucket_name = os.environ["GCS_BUCKET"]
        client = gcs.Client()
        blob = client.bucket(bucket_name).blob(DATA_KEY)
        blob.upload_from_string(json.dumps(data, ensure_ascii=False, indent=2), content_type="application/json")
    except ImportError:
        print("[WARN] google-cloud-storage non installé — fallback local"); _local_save(data)
    except Exception as e:
        print(f"[ERROR] GCS save: {e}"); _local_save(data)

# ── AZURE BLOB STORAGE ────────────────────────────────────
def _azure_load():
    try:
        from azure.storage.blob import BlobServiceClient
        client = BlobServiceClient.from_connection_string(os.environ["AZURE_CONN_STR"])
        blob   = client.get_blob_client(container=os.environ.get("AZURE_CONTAINER","cmm-data"), blob=DATA_KEY)
        return json.loads(blob.download_blob().readall().decode("utf-8"))
    except Exception as e:
        if "BlobNotFound" in str(e) or "ResourceNotFound" in str(e): return dict(EMPTY_DB)
        print(f"[ERROR] Azure load: {e}"); return _local_load()

def _azure_save(data):
    try:
        from azure.storage.blob import BlobServiceClient
        container = os.environ.get("AZURE_CONTAINER","cmm-data")
        client    = BlobServiceClient.from_connection_string(os.environ["AZURE_CONN_STR"])
        blob      = client.get_blob_client(container=container, blob=DATA_KEY)
        blob.upload_blob(json.dumps(data, ensure_ascii=False, indent=2), overwrite=True,
                         content_settings={"content_type": "application/json"})
    except Exception as e:
        print(f"[ERROR] Azure save: {e}"); _local_save(data)

# ── DISPATCHER ────────────────────────────────────────────
def load_data():
    return {"gcs":_gcs_load,"azure":_azure_load}.get(BACKEND,_local_load)()

def save_data(data):
    {"gcs":_gcs_save,"azure":_azure_save}.get(BACKEND,_local_save)(data)

# ── HTTP HANDLER ──────────────────────────────────────────
class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"[{datetime.now().strftime('%H:%M:%S')}] {fmt % args}")

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin","*")
        self.send_header("Access-Control-Allow-Methods","GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers","Content-Type")

    def do_OPTIONS(self):
        self.send_response(200); self._cors(); self.end_headers()

    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/data":
            try:
                body = json.dumps(load_data(), ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type","application/json; charset=utf-8")
                self.send_header("Cache-Control","no-store")
                self._cors(); self.end_headers(); self.wfile.write(body)
            except Exception as e: self._err(500, str(e))
        elif p in ("/","/index.html"):
            if not os.path.exists(HTML_PATH): self._err(404,"index.html introuvable"); return
            with open(HTML_PATH,"rb") as f: body=f.read()
            self.send_response(200)
            self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Cache-Control","no-store")
            self.end_headers(); self.wfile.write(body)
        elif p == "/health":
            info = {"status":"ok","backend":BACKEND,"time":datetime.now().isoformat()}
            self.send_response(200); self.send_header("Content-Type","application/json")
            self.end_headers(); self.wfile.write(json.dumps(info).encode())
        else: self._err(404,"Not found")

    def do_POST(self):
        if self.path.split("?")[0] == "/data":
            try:
                length = int(self.headers.get("Content-Length",0))
                data   = json.loads(self.rfile.read(length).decode("utf-8"))
                save_data(data)
                self.send_response(200); self.send_header("Content-Type","application/json")
                self._cors(); self.end_headers(); self.wfile.write(b'{"ok":true}')
            except Exception as e: self._err(500, str(e))
        else: self._err(404,"Not found")

    def _err(self, code, msg):
        body = json.dumps({"error":msg}).encode()
        self.send_response(code); self.send_header("Content-Type","application/json")
        self.end_headers(); self.wfile.write(body)

# ── MAIN ──────────────────────────────────────────────────
if __name__ == "__main__":
    labels = {
        "local": f"Fichier local ({LOCAL_PATH})",
        "gcs":   f"GCP Cloud Storage — bucket: {os.environ.get('GCS_BUCKET','(GCS_BUCKET non défini)')}",
        "azure": f"Azure Blob — container: {os.environ.get('AZURE_CONTAINER','cmm-data')}",
    }
    print(f"\n  OACA CMM Server  |  http://localhost:{PORT}  |  Storage: {labels.get(BACKEND,BACKEND)}\n")
    if BACKEND == "local" and not os.path.exists(LOCAL_PATH):
        _local_save(dict(EMPTY_DB)); print(f"  [init] {DATA_KEY} créé.")
    server = http.server.HTTPServer(("", PORT), Handler)
    try: server.serve_forever()
    except KeyboardInterrupt: print("\n  Arrêté.")
