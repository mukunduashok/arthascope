#!/bin/sh
# The `backup` service: dumps the database when the worker asks for it, by creating /backups/request.
# The dump lands in /backups/pending (the worker encrypts it, uploads it to Drive and removes it). It connects as
# the restricted application role, which can read every table; it never sees the owner password.
set -u
umask 077
dir=/backups
mkdir -p "$dir/pending"
echo "Backup service ready; waiting for requests."
while true; do
  if [ -e "$dir/request" ]; then
    rm -f "$dir/request"
    name="arthascope-$(date -u +%Y%m%d-%H%M%S).dump"
    # Written under a temporary name so the worker never picks up half a file.
    if pg_dump -h db -U arthascope_app -d arthascope -Fc --no-owner --no-privileges -f "$dir/pending/$name.part"; then
      mv "$dir/pending/$name.part" "$dir/pending/$name"
      echo "Dumped $name"
    else
      rm -f "$dir/pending/$name.part"
      date -u > "$dir/dump-error"
      echo "pg_dump failed" >&2
    fi
  fi
  sleep 15
done
