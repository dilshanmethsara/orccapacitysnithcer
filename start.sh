#!/bin/sh
# Makes the OCI config from env vars, then keeps asking Oracle for a free VM.
# Env: OCI_USER, OCI_FINGERPRINT, OCI_TENANCY, OCI_REGION, OCI_SSH_PUBKEY,
#      and OCI_KEY_B64 (base64 of the key) or OCI_KEY (raw PEM).
set -eu

mkdir -p "$HOME/.oci" "$HOME/.ssh"

if [ -n "${OCI_KEY_B64:-}" ]; then
  printf '%s' "$OCI_KEY_B64" | base64 -d > "$HOME/.oci/oci_api_key.pem"
elif [ -n "${OCI_KEY:-}" ]; then
  printf '%s\n' "$OCI_KEY" > "$HOME/.oci/oci_api_key.pem"
else
  echo "No OCI_KEY_B64 or OCI_KEY set." >&2
  exit 1
fi
chmod 600 "$HOME/.oci/oci_api_key.pem"

printf '%s\n' "$OCI_SSH_PUBKEY" > "$HOME/.ssh/lankaedu_oracle.pub"

{
  echo "[DEFAULT]"
  echo "user=$OCI_USER"
  echo "fingerprint=$OCI_FINGERPRINT"
  echo "tenancy=$OCI_TENANCY"
  echo "region=${OCI_REGION:-ap-mumbai-1}"
  echo "key_file=$HOME/.oci/oci_api_key.pem"
} > "$HOME/.oci/config"

exec python snatch.py --minutes 0
