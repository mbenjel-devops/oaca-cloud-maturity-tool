#!/usr/bin/env python3
"""
OACA CMM Assessment Server v2
===============================
Two-interface tool:
  - Admin interface (Smals)    : no token in URL → full management
  - Institution interface      : ?token=XXX in URL → self-service wizard

Storage layout (GCS or local):
  admin/institutions.json          ← list of all institutions + tokens
  institutions/TOKEN_XXX.json      ← answers for each institution

Storage backends:
  STORAGE_BACKEND=gcs   + GCS_BUCKET=...
  STORAGE_BACKEND=azure + AZURE_CONN_STR=... + AZURE_CONTAINER=...
  STORAGE_BACKEND=local (default)

Endpoints:
  GET  /                           → index.html
  GET  /health                     → server status
  GET  /api/admin/institutions     → list all institutions
  POST /api/admin/institutions     → create institution (generates token)
  DELETE /api/admin/institutions/<token> → delete institution
  GET  /api/institution/<token>    → get institution data + answers
  POST /api/institution/<token>    → save answers (auto-saves)
  POST /api/institution/<token>/submit → mark as submitted
  GET  /api/institution/<token>/pdf    → download PDF report
  GET  /api/admin/pdf/<token>          → admin download PDF
"""

import http.server
import json
import os
import re
import secrets
import shutil
from datetime import datetime
from urllib.parse import urlparse, parse_qs

PORT      = int(os.environ.get("PORT", 8080))
BACKEND   = os.environ.get("STORAGE_BACKEND", "local").lower()
BUCKET    = os.environ.get("GCS_BUCKET", "")
HTML_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
LOCAL_DIR = os.path.dirname(os.path.abspath(__file__))

ADMIN_KEY   = "admin/institutions.json"
INST_PREFIX = "institutions/"

EMPTY_ADMIN = {"institutions": [], "version": "2.0"}

# ─────────────────────────────────────────────────────────────
# STORAGE LAYER
# ─────────────────────────────────────────────────────────────

def _local_read(key):
    path = os.path.join(LOCAL_DIR, key.replace("/", os.sep))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return None

def _local_write(key, data):
    path = os.path.join(LOCAL_DIR, key.replace("/", os.sep))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def _local_delete(key):
    path = os.path.join(LOCAL_DIR, key.replace("/", os.sep))
    if os.path.exists(path):
        os.remove(path)

def _gcs_client():
    from google.cloud import storage as gcs
    return gcs.Client()

def _gcs_read(key):
    try:
        client = _gcs_client()
        blob = client.bucket(BUCKET).blob(key)
        if blob.exists():
            return json.loads(blob.download_as_text(encoding="utf-8"))
        return None
    except Exception as e:
        print(f"[GCS READ ERROR] {key}: {e}")
        return _local_read(key)

def _gcs_write(key, data):
    try:
        client = _gcs_client()
        blob = client.bucket(BUCKET).blob(key)
        blob.upload_from_string(
            json.dumps(data, ensure_ascii=False, indent=2),
            content_type="application/json"
        )
    except Exception as e:
        print(f"[GCS WRITE ERROR] {key}: {e}")
        _local_write(key, data)

def _gcs_delete(key):
    try:
        client = _gcs_client()
        blob = client.bucket(BUCKET).blob(key)
        if blob.exists():
            blob.delete()
    except Exception as e:
        print(f"[GCS DELETE ERROR] {key}: {e}")

def storage_read(key):
    if BACKEND == "gcs":   return _gcs_read(key)
    return _local_read(key)

def storage_write(key, data):
    if BACKEND == "gcs":   _gcs_write(key, data)
    else:                  _local_write(key, data)

def storage_delete(key):
    if BACKEND == "gcs":   _gcs_delete(key)
    else:                  _local_delete(key)

# ─────────────────────────────────────────────────────────────
# BUSINESS LOGIC
# ─────────────────────────────────────────────────────────────

def get_admin():
    data = storage_read(ADMIN_KEY)
    return data if data else dict(EMPTY_ADMIN)

def save_admin(data):
    storage_write(ADMIN_KEY, data)

def get_institution(token):
    return storage_read(INST_PREFIX + token + ".json")

def save_institution(token, data):
    data["lastSaved"] = datetime.now().isoformat()
    storage_write(INST_PREFIX + token + ".json", data)

def delete_institution_data(token):
    storage_delete(INST_PREFIX + token + ".json")

def generate_token():
    return secrets.token_urlsafe(16)

def find_institution(token):
    admin = get_admin()
    return next((i for i in admin["institutions"] if i["token"] == token), None)

# ─────────────────────────────────────────────────────────────
# PDF GENERATION
# ─────────────────────────────────────────────────────────────

CMM_DOMAINS = [
    {"id":"1","name":"Finance"},{"id":"2","name":"Enterprise Strategy"},
    {"id":"3","name":"Structure"},{"id":"4","name":"Culture"},
    {"id":"5","name":"Skills"},{"id":"6","name":"Compliance"},
    {"id":"7","name":"Governance & Control"},{"id":"8","name":"Business Process"},
    {"id":"9","name":"Procurement"},{"id":"10","name":"Commercial"},
    {"id":"11","name":"Portfolio Mgmt"},{"id":"12","name":"Projects"},
    {"id":"13","name":"IT Operations"},{"id":"14","name":"Management Tools"},
    {"id":"15","name":"Security"},{"id":"16","name":"Info Lifecycle Mgmt"},
    {"id":"17","name":"DevOps"},{"id":"18","name":"PaaS"},
    {"id":"19","name":"IPaaS"},{"id":"20","name":"IT Architecture"},
    {"id":"21","name":"Applications"},{"id":"22","name":"SaaS"},
    {"id":"23","name":"Data"},{"id":"24","name":"IaaS"},
    {"id":"25","name":"Storage as a Service"},{"id":"26","name":"Networking"},
    {"id":"27","name":"AI Models"},{"id":"28","name":"IoT"},
    {"id":"29","name":"APIs"},{"id":"30","name":"Config Management"},
    {"id":"31","name":"Code Development"},
]
NT_IDS = {str(i) for i in range(1, 13)}
LVL_LABELS = ["None","Initial","Repeatable","Defined","Managed","Optimized"]
LVL_COLORS = ["#9ca3af","#ef4444","#f97316","#eab308","#22c55e","#8b5cf6"]

def domain_score(domain_id, answers):
    prefix = domain_id + "."
    vals = [v for k, v in answers.items() if k.startswith(prefix)]
    return round(sum(vals) / len(vals), 2) if vals else 0

def overall_score(answers):
    vals = list(answers.values())
    return round(sum(vals) / len(vals), 2) if vals else 0

def generate_pdf_html(institution, inst_data):
    answers = inst_data.get("answers", {})
    overall = overall_score(answers)
    answered = len(answers)
    total = 290
    lvl = min(5, round(overall))
    submitted = inst_data.get("submittedAt", inst_data.get("lastSaved", ""))[:10]

    pill_bg = ["#f3f4f6","#fee2e2","#ffedd5","#fef9c3","#dcfce7","#ede9fe"]
    pill_fg = ["#374151","#b91c1c","#c2410c","#854d0e","#15803d","#6d28d9"]

    nt_rows = ""
    t_rows  = ""
    for d in CMM_DOMAINS:
        sc = domain_score(d["id"], answers)
        pct = round((sc / 5) * 100)
        color = LVL_COLORS[round(sc)] if sc > 0 else "#e5e7eb"
        row = f"""<tr>
          <td style="padding:5px 8px;font-size:12px;border-bottom:1px solid #e5e7eb;width:200px">{d['name']}</td>
          <td style="padding:5px 8px;border-bottom:1px solid #e5e7eb">
            <div style="background:#f3f4f6;border-radius:3px;height:8px;overflow:hidden">
              <div style="width:{pct}%;height:100%;background:{color};border-radius:3px"></div>
            </div>
          </td>
          <td style="padding:5px 8px;font-size:12px;font-weight:600;border-bottom:1px solid #e5e7eb;text-align:right;width:40px">
            {sc:.1f if sc > 0 else "—"}
          </td>
        </tr>"""
        if d["id"] in NT_IDS:
            nt_rows += row
        else:
            t_rows += row

    skipped = inst_data.get("skipped", [])
    skipped_html = ""
    if skipped:
        skipped_names = [d["name"] for d in CMM_DOMAINS if d["id"] in skipped]
        skipped_html = f"""<div style="margin-top:20px">
          <h2 style="font-size:12px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;color:#6b7280;margin-bottom:8px">
            Skipped / Not Applicable Domains
          </h2>
          <p style="font-size:12px;color:#374151">{", ".join(skipped_names)}</p>
        </div>"""

    notes = institution.get("notes", "")
    notes_html = f"""<div style="margin-top:20px">
      <h2 style="font-size:12px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;color:#6b7280;margin-bottom:8px">Notes</h2>
      <p style="font-size:12px;color:#374151;line-height:1.6">{notes}</p>
    </div>""" if notes else ""

    return f"""<!DOCTYPE html><html><head><meta charset="UTF-8">
<style>
  body{{font-family:Arial,sans-serif;margin:0;padding:28px;color:#111;font-size:13px}}
  h1{{font-size:19px;font-weight:700;margin-bottom:3px}}
  h2{{font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;color:#6b7280;margin:18px 0 8px}}
  .header{{border-bottom:2px solid #2563eb;padding-bottom:14px;margin-bottom:18px}}
  .meta{{display:flex;gap:28px;margin-top:10px;flex-wrap:wrap}}
  .meta-item{{font-size:11px;color:#6b7280}}.meta-item strong{{display:block;font-size:13px;color:#111}}
  .score-box{{display:inline-block;background:#eff6ff;border:2px solid #2563eb;border-radius:10px;padding:10px 20px;text-align:center;margin-bottom:18px}}
  .score-box .big{{font-size:32px;font-weight:700;color:#2563eb}}
  .score-box .sub{{font-size:11px;color:#6b7280;margin-top:2px}}
  .pill{{display:inline-block;padding:2px 8px;border-radius:9px;font-size:11px;font-weight:600}}
  table{{width:100%;border-collapse:collapse}}
  .footer{{margin-top:28px;padding-top:10px;border-top:1px solid #e5e7eb;font-size:10px;color:#9ca3af;text-align:center}}
  @media print{{body{{padding:16px}}}}
</style></head><body>
<div class="header">
  <h1>OACA CMM Assessment Report — v4.10</h1>
  <div class="meta">
    <div class="meta-item"><strong>{institution.get('name','')}</strong>Institution</div>
    <div class="meta-item"><strong>{submitted}</strong>Assessment date</div>
    {"<div class='meta-item'><strong>"+institution.get('sector','')+"</strong>Sector</div>" if institution.get('sector') else ""}
    {"<div class='meta-item'><strong>"+institution.get('contact','')+"</strong>Contact</div>" if institution.get('contact') else ""}
  </div>
</div>
<div style="display:flex;gap:20px;align-items:flex-start;margin-bottom:18px;flex-wrap:wrap">
  <div class="score-box">
    <div class="big">{overall:.2f}</div>
    <div class="sub">Overall CMM score / 5</div>
    <div style="margin-top:6px">
      <span class="pill" style="background:{pill_bg[lvl]};color:{pill_fg[lvl]}">{LVL_LABELS[lvl]}</span>
    </div>
  </div>
  <div style="flex:1;min-width:180px">
    <div style="font-size:11px;margin-bottom:5px;color:#6b7280">Completion</div>
    <div style="font-size:26px;font-weight:700">{round(answered/total*100)}%</div>
    <div style="font-size:11px;color:#6b7280;margin-bottom:6px">{answered} / {total} questions</div>
    <div style="background:#e5e7eb;border-radius:4px;height:7px;overflow:hidden">
      <div style="width:{round(answered/total*100)}%;height:100%;background:#2563eb;border-radius:4px"></div>
    </div>
  </div>
</div>
<h2>Non-Technical Domains</h2>
<table><tbody>{nt_rows}</tbody></table>
<h2 style="margin-top:18px">Technical Domains</h2>
<table><tbody>{t_rows}</tbody></table>
{skipped_html}
{notes_html}
<div class="footer">Generated by OACA CMM Assessment Tool v2.0 · Smals · {datetime.now().strftime("%Y-%m-%d")}</div>
</body></html>"""

# ─────────────────────────────────────────────────────────────
# HTTP HANDLER
# ─────────────────────────────────────────────────────────────

class Handler(http.server.BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):
        print(f"[{datetime.now().strftime('%H:%M:%S')}] {fmt % args}")

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,DELETE,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def do_OPTIONS(self):
        self.send_response(200); self._cors(); self.end_headers()

    def _json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self._cors(); self.end_headers(); self.wfile.write(body)

    def _err(self, code, msg):
        self._json({"error": msg}, code)

    def _html(self, html_str):
        body = html_str.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers(); self.wfile.write(body)

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length).decode("utf-8")) if length else {}

    def do_GET(self):
        parsed = urlparse(self.path)
        p = parsed.path.rstrip("/")
        parts = [x for x in p.split("/") if x]

        # ── Serve HTML ──
        if p in ("", "/", "/index.html"):
            if not os.path.exists(HTML_PATH):
                self._err(404, "index.html not found"); return
            with open(HTML_PATH, "rb") as f: body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers(); self.wfile.write(body)
            return

        # ── Health ──
        if p == "/health":
            self._json({"status": "ok", "backend": BACKEND, "version": "2.0",
                        "time": datetime.now().isoformat()}); return

        # ── Admin: list institutions ──
        if p == "/api/admin/institutions":
            self._json(get_admin()); return

        # ── Admin: PDF for a token ──
        if len(parts) == 4 and parts[:3] == ["api","admin","pdf"]:
            token = parts[3]
            institution = find_institution(token)
            if not institution: self._err(404, "Institution not found"); return
            inst_data = get_institution(token) or {"answers": {}}
            html = generate_pdf_html(institution, inst_data)
            self._html(html); return

        # ── Institution: get data ──
        if len(parts) == 3 and parts[:2] == ["api","institution"]:
            token = parts[2]
            institution = find_institution(token)
            if not institution: self._err(404, "Invalid or expired token"); return
            inst_data = get_institution(token) or {"answers": {}, "skipped": []}
            self._json({"institution": institution, "data": inst_data}); return

        # ── Institution: PDF ──
        if len(parts) == 4 and parts[:2] == ["api","institution"] and parts[3] == "pdf":
            token = parts[2]
            institution = find_institution(token)
            if not institution: self._err(404, "Invalid token"); return
            inst_data = get_institution(token) or {"answers": {}}
            html = generate_pdf_html(institution, inst_data)
            self._html(html); return

        self._err(404, "Not found")

    def do_POST(self):
        parsed = urlparse(self.path)
        p = parsed.path.rstrip("/")
        parts = [x for x in p.split("/") if x]

        # ── Admin: create institution ──
        if p == "/api/admin/institutions":
            try:
                body = self._read_body()
                name = body.get("name", "").strip()
                if not name: self._err(400, "Name is required"); return
                token = generate_token()
                admin = get_admin()
                institution = {
                    "token":     token,
                    "name":      name,
                    "sector":    body.get("sector", "").strip(),
                    "contact":   body.get("contact", "").strip(),
                    "notes":     body.get("notes", "").strip(),
                    "createdAt": datetime.now().isoformat(),
                    "status":    "created",   # created | started | submitted
                    "lastActivity": None,
                }
                admin["institutions"].append(institution)
                save_admin(admin)
                # Init empty data file
                save_institution(token, {"answers": {}, "skipped": [], "createdAt": datetime.now().isoformat()})
                self._json({"ok": True, "institution": institution})
            except Exception as e:
                self._err(500, str(e))
            return

        # ── Institution: save answers ──
        if len(parts) == 3 and parts[:2] == ["api","institution"]:
            token = parts[2]
            institution = find_institution(token)
            if not institution: self._err(404, "Invalid token"); return
            try:
                body = self._read_body()
                inst_data = get_institution(token) or {"answers": {}, "skipped": []}
                if "answers" in body: inst_data["answers"] = body["answers"]
                if "skipped" in body: inst_data["skipped"] = body["skipped"]
                if "assessmentDate" in body: inst_data["assessmentDate"] = body["assessmentDate"]
                save_institution(token, inst_data)
                # Update status in admin
                admin = get_admin()
                for i in admin["institutions"]:
                    if i["token"] == token:
                        if i["status"] == "created": i["status"] = "started"
                        i["lastActivity"] = datetime.now().isoformat()
                        if "assessmentDate" in body: i["assessmentDate"] = body["assessmentDate"]
                        break
                save_admin(admin)
                self._json({"ok": True, "lastSaved": inst_data["lastSaved"]})
            except Exception as e:
                self._err(500, str(e))
            return

        # ── Institution: submit ──
        if len(parts) == 4 and parts[:2] == ["api","institution"] and parts[3] == "submit":
            token = parts[2]
            institution = find_institution(token)
            if not institution: self._err(404, "Invalid token"); return
            try:
                inst_data = get_institution(token) or {"answers": {}, "skipped": []}
                inst_data["submittedAt"] = datetime.now().isoformat()
                save_institution(token, inst_data)
                admin = get_admin()
                for i in admin["institutions"]:
                    if i["token"] == token:
                        i["status"] = "submitted"
                        i["lastActivity"] = datetime.now().isoformat()
                        break
                save_admin(admin)
                self._json({"ok": True})
            except Exception as e:
                self._err(500, str(e))
            return

        self._err(404, "Not found")

    def do_DELETE(self):
        parsed = urlparse(self.path)
        p = parsed.path.rstrip("/")
        parts = [x for x in p.split("/") if x]

        # ── Admin: delete institution ──
        if len(parts) == 4 and parts[:3] == ["api","admin","institutions"]:
            token = parts[3]
            try:
                admin = get_admin()
                admin["institutions"] = [i for i in admin["institutions"] if i["token"] != token]
                save_admin(admin)
                delete_institution_data(token)
                self._json({"ok": True})
            except Exception as e:
                self._err(500, str(e))
            return

        self._err(404, "Not found")

# ─────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    backend_info = {
        "local": f"Local files in {LOCAL_DIR}",
        "gcs":   f"GCP Cloud Storage — bucket: {BUCKET or '(GCS_BUCKET not set)'}",
        "azure": f"Azure Blob — container: {os.environ.get('AZURE_CONTAINER','cmm-data')}",
    }.get(BACKEND, BACKEND)

    print(f"\n  OACA CMM v2  |  http://localhost:{PORT}  |  {backend_info}\n")

    if BACKEND == "local":
        admin_path = os.path.join(LOCAL_DIR, "admin", "institutions.json")
        if not os.path.exists(admin_path):
            os.makedirs(os.path.join(LOCAL_DIR, "admin"), exist_ok=True)
            os.makedirs(os.path.join(LOCAL_DIR, "institutions"), exist_ok=True)
            with open(admin_path, "w") as f:
                json.dump(dict(EMPTY_ADMIN), f, indent=2)
            print("  [init] admin/institutions.json created.")

    server = http.server.HTTPServer(("", PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Server stopped.")
