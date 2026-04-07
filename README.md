# OACA CMM Assessment Tool v2 — Self-service institutions

## What's new vs v1

- **Dual interface**: admin (Smals) vs institution (token-based)
- **Token links**: unique URL per institution, generated from admin panel
- **Wizard UX**: one domain at a time, skip N/A domains, auto-save
- **Resume**: institution can return anytime via the same link
- **PDF report**: downloadable from admin panel or institution submit screen
- **Compare**: side-by-side radar + delta table between any two institutions
- **Storage**: one JSON file per institution in GCS (no collision risk)

## Storage layout (GCS)

```
YOUR_BUCKET/
├── admin/
│   └── institutions.json       ← list + tokens + statuses
└── institutions/
    ├── TOKEN_abc123.json        ← institution A answers
    ├── TOKEN_def456.json        ← institution B answers
    └── ...
```

## Local development

```bash
python server.py
# → http://localhost:8080        (admin interface)
# → http://localhost:8080/?token=XXX  (institution wizard)
```

## GCP Cloud Run deployment

Same commands as v1 — just point to a different bucket and service name:

```bash
# New bucket for v2
gsutil mb -l europe-west1 gs://smals-cmm-data-v2

# Build
gcloud builds submit \
  --tag europe-west1-docker.pkg.dev/TON_PROJECT_ID/cmm-repo/cmm-app-v2:latest

# Deploy (separate service from v1)
gcloud run deploy cmm-assessment-v2 \
  --image europe-west1-docker.pkg.dev/TON_PROJECT_ID/cmm-repo/cmm-app-v2:latest \
  --region europe-west1 \
  --port 8080 \
  --service-account cmm-sa@TON_PROJECT_ID.iam.gserviceaccount.com \
  --set-env-vars STORAGE_BACKEND=gcs,GCS_BUCKET=smals-cmm-data-v2 \
  --allow-unauthenticated \
  --memory 256Mi
```

## Workflow

1. Admin opens the tool (no token in URL)
2. Admin creates an institution → gets a unique link
3. Admin copies and sends the link to the institution by email
4. Institution opens the link → wizard starts
5. Institution answers, skips N/A domains, saves as they go
6. Institution submits → PDF available
7. Admin sees status in dashboard, downloads PDF report

## API endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | / | Serves index.html |
| GET | /health | Server status |
| GET | /api/admin/institutions | List all institutions |
| POST | /api/admin/institutions | Create institution + generate token |
| DELETE | /api/admin/institutions/:token | Delete institution |
| GET | /api/admin/pdf/:token | Admin PDF download |
| GET | /api/institution/:token | Get institution data + answers |
| POST | /api/institution/:token | Save answers (auto-save) |
| POST | /api/institution/:token/submit | Mark as submitted |
| GET | /api/institution/:token/pdf | Institution PDF download |
