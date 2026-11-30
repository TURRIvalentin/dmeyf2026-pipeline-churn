# Imagen de la app de Streamlit para Cloud Run (python infra/gcp.py deploy-app).
# Corre con la cuenta de servicio churn-app: gcloud toma sus credenciales del servidor de metadata, sin claves.
# Los datos nunca entran a la imagen: .gcloudignore excluye datos/, salidas y cualquier CSV.
FROM python:3.11-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl gnupg openssh-client libgomp1 \
 && curl -fsSL https://packages.cloud.google.com/apt/doc/apt-key.gpg | gpg --dearmor -o /usr/share/keyrings/cloud.google.gpg \
 && echo "deb [signed-by=/usr/share/keyrings/cloud.google.gpg] https://packages.cloud.google.com/apt cloud-sdk main" \
      > /etc/apt/sources.list.d/google-cloud-sdk.list \
 && apt-get update && apt-get install -y --no-install-recommends google-cloud-cli \
 && apt-get purge -y gnupg && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements-app.txt ./
RUN pip install --no-cache-dir -r requirements-app.txt

COPY . .

# CHURN_NUBE: la app usa la subida directa al bucket y pide la clave del link (CHURN_CLAVE, la pone deploy-app)
ENV CHURN_NUBE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1
CMD streamlit run app/app.py --server.port=${PORT:-8080} --server.address=0.0.0.0 --server.headless=true \
    --browser.gatherUsageStats=false
