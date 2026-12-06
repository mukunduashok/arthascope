#!/usr/bin/env bash
# Encrypted backup and restore of the ArthaScope database (run from anywhere; uses the compose project here).
#
#   tools/backup.sh backup  <passphrase-file> [folder]        write <folder>/arthascope-YYYYmmdd-HHMMSS.dump.enc
#   tools/backup.sh restore <passphrase-file> <backup-file> [database]
#
# The passphrase file holds one line and must not be readable by others (chmod 600). Keep it, and
# ARTHASCOPE_ENCRYPTION_KEY, somewhere other than next to the backups: the dump holds everything except those.
# Old backups are pruned: the newest $KEEP (default 14) stay.
set -euo pipefail

cd "$(dirname "$0")/.."
compose=(docker compose)
mode=${1:?usage: backup.sh backup|restore <passphrase-file> ...}
passfile=${2:?passphrase file missing}

[ -s "$passfile" ] || { echo "Passphrase file is missing or empty: $passfile" >&2; exit 1; }
if [ -n "$(find "$passfile" -perm /077)" ]; then
  echo "Passphrase file must not be readable by others: chmod 600 $passfile" >&2
  exit 1
fi
openssl_args=(-aes-256-cbc -pbkdf2 -iter 600000 -pass "file:$passfile")

case "$mode" in
  backup)
    folder=${3:-backups}
    mkdir -p "$folder"
    chmod 700 "$folder"
    out="$folder/arthascope-$(date +%Y%m%d-%H%M%S).dump.enc"
    # Custom format is compressed and restores selectively; written to a temp name so a failure leaves no half file.
    "${compose[@]}" exec -T db pg_dump -U arthascope -Fc arthascope | openssl enc -e "${openssl_args[@]}" > "$out.part"
    mv "$out.part" "$out"
    chmod 600 "$out"
    echo "Wrote $out"
    # shellcheck disable=SC2012
    ls -1t "$folder"/arthascope-*.dump.enc | tail -n +"$(( ${KEEP:-14} + 1 ))" | xargs -r rm --
    ;;
  restore)
    file=${3:?backup file missing}
    database=${4:-arthascope}
    # Never into a database that has tables: restoring over live data would mix the two.
    tables=$("${compose[@]}" exec -T db psql -U arthascope -d postgres -tAc \
      "SELECT 1 FROM pg_database WHERE datname = '$database'" | tr -d '[:space:]')
    if [ "$tables" = "1" ]; then
      echo "Database $database already exists. Drop it first, or restore into another name (4th argument)." >&2
      exit 1
    fi
    "${compose[@]}" exec -T db createdb -U arthascope "$database"
    # A failed restore must not leave a half-filled database that looks usable.
    trap '"${compose[@]}" exec -T db dropdb -U arthascope --if-exists "$database"' ERR
    "${compose[@]}" exec -T db psql -U arthascope -d "$database" -qc "CREATE EXTENSION IF NOT EXISTS vector"
    openssl enc -d "${openssl_args[@]}" < "$file" \
      | "${compose[@]}" exec -T db pg_restore -U arthascope -d "$database" --no-owner --exit-on-error
    trap - ERR
    echo "Restored into database $database"
    ;;
  *)
    echo "Unknown mode: $mode" >&2
    exit 1
    ;;
esac
