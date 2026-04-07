FROM python:3.11-slim

WORKDIR /app

COPY index.html .
COPY server.py .

# Uncomment for GCP Cloud Storage:
RUN pip install --no-cache-dir google-cloud-storage

# Uncomment for Azure Blob Storage:
# RUN pip install --no-cache-dir azure-storage-blob

EXPOSE 8080

CMD ["python", "server.py"]
