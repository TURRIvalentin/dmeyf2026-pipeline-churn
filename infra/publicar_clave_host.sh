#!/usr/bin/env bash
# Script de arranque de la VM. Lo instalan `python infra/gcp.py crear-vm` y `publicar-clave-host`.
# Publica la clave PÚBLICA de host ed25519 en los guest attributes de la VM, para que la app y gcp.py
# verifiquen la huella del servidor por la API de Compute (gcp.huella_host) en lugar de preguntarla.
# Solo lee el archivo .pub: la clave privada del host nunca sale de la VM.
set -euo pipefail
PUB=/etc/ssh/ssh_host_ed25519_key.pub
URL=http://metadata.google.internal/computeMetadata/v1/instance/guest-attributes/hostkeys/ssh-ed25519
# El valor es solo el blob en base64 (el segundo campo del .pub): es lo que decodifica gcp.huella_host.
curl -sf -X PUT -H 'Metadata-Flavor: Google' --data "$(cut -d' ' -f2 "$PUB")" "$URL"
