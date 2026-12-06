#!/bin/sh
# Local showcase/CI only. Never echo init material, AppRole secrets or tokens.
set -eu
umask 077
export BAO_ADDR="${BAO_ADDR:-http://openbao:8200}"
state="${OPENBAO_INIT_DIR:-/init}"
credentials="${OPENBAO_CREDENTIALS_DIR:-/credentials}"
mount="${OPENBAO_TRANSIT_MOUNT:-transit}"
mkdir -p "$state" "$credentials"
attempt=0
until bao status >/dev/null 2>&1 || test "$?" = 2; do
  attempt=$((attempt + 1))
  test "$attempt" -lt 60
  sleep 1
done
if test ! -s "$state/material"; then
  bao operator init -key-shares=1 -key-threshold=1 > "$state/material"
fi
unseal=$(awk '/Unseal Key 1:/ {print $4}' "$state/material")
export BAO_TOKEN=$(awk '/Initial Root Token:/ {print $4}' "$state/material")
bao operator unseal "$unseal" >/dev/null
unset unseal
bao secrets list -format=json | grep -q "\"$mount/\"" || bao secrets enable -path="$mount" transit >/dev/null
bao auth list -format=json | grep -q '"approle/"' || bao auth enable approle >/dev/null
bao audit list -format=json | grep -q '"file/"'

policy() {
  role=$1
  paths=$2
  caps=$3
  content=""
  for path in $paths; do
    content="$content path \"$mount/$path\" { capabilities = [$caps] }"
  done
  # Renewal is the only token-management privilege. No default policy.
  content="$content path \"auth/token/renew-self\" { capabilities = [\"update\"] }"
  printf '%s\n' "$content" | bao policy write "$role" - >/dev/null
  ttl=3600
  case "$role" in tf-key-rotate|tf-tenant-purge) ttl=900 ;; esac
  bao write "auth/approle/role/$role" token_policies="$role" token_no_default_policy=true \
    token_ttl="${ttl}s" token_max_ttl="${ttl}s" secret_id_ttl=0 >/dev/null
  # Runtime credentials are deliberately scoped to separate read-only mounts.
  mkdir -p "$credentials/$role"
  if test ! -s "$credentials/$role/secret_id"; then
    bao read -field=role_id "auth/approle/role/$role/role-id" > "$credentials/$role/role_id"
    bao write -field=secret_id -f "auth/approle/role/$role/secret-id" > "$credentials/$role/secret_id"
  fi
  # The app image's non-root user must read these local-only credential files.
  chmod 755 "$credentials" "$credentials/$role"
  chmod 444 "$credentials/$role/role_id" "$credentials/$role/secret_id"
}
policy tf-api 'datakey/plaintext/tf-kek-* decrypt/tf-kek-* hmac/tf-hmac-*' '"update"'
policy tf-backfill 'datakey/plaintext/tf-kek-* decrypt/tf-kek-* hmac/tf-hmac-*' '"update"'
policy tf-notification 'decrypt/tf-kek-*' '"update"'
policy tf-onboarding 'decrypt/tf-kek-*' '"update"'
policy tf-rewrap 'rewrap/tf-kek-*' '"update"'
# Single-segment rules cannot authorize nested mutation endpoints. A prefix glob
# allow would outrank a + deny and expose rotation/restore (DUTH-212 verdict).
policy tf-key-provision '' '"update"'
cat <<EOF | bao policy write tf-key-provision - >/dev/null
path "$mount/keys/+" {
  capabilities = ["update"]
  required_parameters = ["type", "exportable", "allow_plaintext_backup", "auto_rotate_period"]
  allowed_parameters = {
    "type" = ["aes256-gcm96", "hmac"]
    "key_size" = ["32"]
    "exportable" = [false]
    "allow_plaintext_backup" = [false]
    "auto_rotate_period" = ["0"]
  }
}
path "auth/token/renew-self" { capabilities = ["update"] }
EOF
# Operator credentials are issued on demand, never mounted in runtime services.
cat <<EOF | bao policy write tf-key-rotate - >/dev/null
path "$mount/keys/+" { capabilities = ["read"] }
path "$mount/keys/+/rotate" { capabilities = ["update"] }
path "$mount/keys/+/config" {
  capabilities = ["update"]
  required_parameters = ["min_decryption_version"]
  allowed_parameters = { "min_decryption_version" = [] }
}
path "$mount/keys/tf-hmac-*" { capabilities = ["deny"] }
EOF
cat <<EOF | bao policy write tf-tenant-purge - >/dev/null
path "$mount/keys/+" { capabilities = ["read", "delete"] }
path "$mount/keys/+/config" {
  capabilities = ["update"]
  required_parameters = ["deletion_allowed"]
  allowed_parameters = { "deletion_allowed" = [true] }
}
EOF
for role in tf-key-rotate tf-tenant-purge; do
  bao write "auth/approle/role/$role" token_policies="$role" token_no_default_policy=true \
    token_ttl=900s token_max_ttl=900s secret_id_ttl=900s >/dev/null
done
unset BAO_TOKEN
