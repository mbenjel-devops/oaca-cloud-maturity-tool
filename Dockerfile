FROM python:3.11-slim

WORKDIR /app

# Copier les fichiers de l'application
COPY index.html .
COPY server.py .
COPY cmm_data.json .

# Installer les dépendances cloud (optionnelles selon le backend)
# Décommentez selon votre cloud :

# GCP Cloud Storage :
# RUN pip install --no-cache-dir google-cloud-storage

# Azure Blob Storage :
# RUN pip install --no-cache-dir azure-storage-blob

EXPOSE 8080

CMD ["python", "server.py"]
