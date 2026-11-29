#!/usr/bin/env bash
# Prepara la VM. Se corre desde infra/gcp.py preparar-vm; se puede repetir sin romper nada.
#   bash preparar_vm.sh clave               genera (si no existe) la clave de solo lectura del repo y la muestra
#   bash preparar_vm.sh instalar OWNER/REPO instala Python, clona o actualiza el repo y arma el entorno
set -euo pipefail
CLAVE="$HOME/.ssh/deploy_churn"
case "${1:-}" in
clave)
    mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
    [ -f "$CLAVE" ] || ssh-keygen -q -t ed25519 -N '' -f "$CLAVE" -C churn-vm
    cat "$CLAVE.pub"
    ;;
instalar)
    REPO="$2"
    DIR="$HOME/$(basename "$REPO")"
    sudo apt-get update -qq
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv python3-pip git >/dev/null
    touch "$HOME/.ssh/known_hosts"
    ssh-keyscan -t ed25519 github.com 2>/dev/null >> "$HOME/.ssh/known_hosts"
    sort -u -o "$HOME/.ssh/known_hosts" "$HOME/.ssh/known_hosts"
    export GIT_SSH_COMMAND="ssh -i $CLAVE -o IdentitiesOnly=yes"
    if [ -d "$DIR/.git" ]; then
        git -C "$DIR" pull --ff-only
    else
        git clone "git@github.com:$REPO.git" "$DIR"
        git -C "$DIR" config core.sshCommand "$GIT_SSH_COMMAND"
    fi
    [ -d "$HOME/venv" ] || python3 -m venv "$HOME/venv"
    "$HOME/venv/bin/pip" install -q --upgrade pip
    "$HOME/venv/bin/pip" install -q -r "$DIR/requirements.txt"
    mkdir -p "$HOME/datos"
    "$HOME/venv/bin/python" -c "import lightgbm, duckdb, sys; print('entorno listo: python', sys.version.split()[0], 'lightgbm', lightgbm.__version__)"
    ;;
*)
    echo "uso: bash preparar_vm.sh clave | instalar OWNER/REPO" >&2
    exit 1
    ;;
esac
