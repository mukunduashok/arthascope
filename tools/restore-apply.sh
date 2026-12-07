#!/bin/sh
# The `restore` service: puts the dump chosen on the dashboard's first screen into the (fresh) database.
# Runs as the database owner. Use tools/restore-from-drive.sh, which also stops and restarts the app (without a
# clone, the same commands are in the README).
set -eu
file=/backups/restore/incoming.dump
if [ ! -s "$file" ]; then
  echo "Nothing to restore. Open the dashboard on this fresh install and choose a backup first." >&2
  exit 1
fi
# The API (which has no owner rights) wrote this file and the owner role will apply it, so look before applying:
# a plain file written by the app user, in the format of a `pg_dump -Fc` file, that pg_restore can read.
if [ -L "$file" ] || [ ! -f "$file" ] || [ "$(stat -c %u "$file")" != "10001" ] \
  || [ "$(head -c 5 "$file")" != "PGDMP" ] || ! pg_restore -l "$file" > /dev/null; then
  echo "$file is not a database dump written by ArthaScope; refusing to apply it." >&2
  exit 1
fi
used=$(psql -h db -U arthascope -d arthascope -tAc "SELECT count(*) FROM auth_credential")
if [ "$used" != "0" ]; then
  echo "This database already has an owner PIN; refusing to overwrite it." >&2
  exit 1
fi
pg_restore -h db -U arthascope -d arthascope --clean --if-exists --no-owner --no-privileges --exit-on-error "$file"
rm -f "$file"
echo "Database restored."
