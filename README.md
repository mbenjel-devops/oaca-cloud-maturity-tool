# OACA CMM Assessment Tool v4.10

## Fichiers

```
cmm_package/
├── index.html        ← Application web complète
├── server.py         ← Serveur Python (détecte GCS / Azure / local)
├── cmm_data.json     ← Base de données (créée au 1er lancement si absente)
├── Dockerfile        ← Pour Cloud Run / Azure Container Apps
└── README.md
```

---

## Démarrage rapide — PC local

```bash
python server.py
# → http://localhost:8080
```

Pas de dépendances externes. Python 3.8+ suffit.

---

## Déploiement GCP — Cloud Run + Cloud Storage

### 1. Créer un bucket GCS

```bash
gsutil mb gs://smals-cmm-data
```

### 2. Décommenter dans Dockerfile

```dockerfile
RUN pip install --no-cache-dir google-cloud-storage
```

### 3. Build + déploiement Cloud Run

```bash
gcloud builds submit --tag europe-west1-docker.pkg.dev/MON_PROJET/cmm/app

gcloud run deploy cmm-assessment \
  --image europe-west1-docker.pkg.dev/MON_PROJET/cmm/app \
  --region europe-west1 \
  --port 8080 \
  --set-env-vars STORAGE_BACKEND=gcs,GCS_BUCKET=smals-cmm-data \
  --service-account cmm-sa@MON_PROJET.iam.gserviceaccount.com \
  --allow-unauthenticated
```

### 4. Permissions du service account

```bash
gsutil iam ch serviceAccount:cmm-sa@MON_PROJET.iam.gserviceaccount.com:roles/storage.objectAdmin gs://smals-cmm-data
```

---

## Déploiement Azure — Container Apps + Blob Storage

### 1. Créer le compte de stockage

```bash
az storage account create --name smalscmm --resource-group rg-cmm --location westeurope
az storage container create --name cmm-data --account-name smalscmm
CONN_STR=$(az storage account show-connection-string --name smalscmm --query connectionString -o tsv)
```

### 2. Décommenter dans Dockerfile

```dockerfile
RUN pip install --no-cache-dir azure-storage-blob
```

### 3. Déploiement Azure Container Apps

```bash
az acr build --registry smalscmm --image cmm-app:latest .

az containerapp create \
  --name cmm-assessment \
  --resource-group rg-cmm \
  --image smalscmm.azurecr.io/cmm-app:latest \
  --target-port 8080 \
  --ingress external \
  --env-vars STORAGE_BACKEND=azure AZURE_CONN_STR="$CONN_STR" AZURE_CONTAINER=cmm-data
```

---

## Variables d'environnement

| Variable          | Valeurs               | Description                          |
|-------------------|-----------------------|--------------------------------------|
| STORAGE_BACKEND   | local / gcs / azure   | Backend (défaut: local)              |
| GCS_BUCKET        | nom-du-bucket         | GCP seulement                        |
| AZURE_CONN_STR    | DefaultEndpoints…     | Azure seulement                      |
| AZURE_CONTAINER   | cmm-data              | Azure (défaut: cmm-data)             |
| CMM_DATA_KEY      | cmm_data.json         | Nom du fichier/objet                 |
| PORT              | 8080                  | Port HTTP                            |

---

## Endpoints

| Endpoint  | Méthode | Description                      |
|-----------|---------|----------------------------------|
| /         | GET     | Sert index.html                  |
| /data     | GET     | Lit la base de données (JSON)    |
| /data     | POST    | Écrit la base de données (JSON)  |
| /health   | GET     | Statut serveur + backend actif   |

---

## Sauvegarde automatique

- Local : copies horodatées _bak_YYYYMMDD_HHMMSS.json (5 dernières conservées)
- GCS / Azure : copie avant chaque écriture dans le même bucket/container

---

## Raccourcis

| Raccourci | Action         |
|-----------|----------------|
| Ctrl+S    | Sauvegarder    |
| Echap     | Fermer modales |
