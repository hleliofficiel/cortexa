#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
if [[ $EUID != 0 ]]; then echo 'Run backups as root.' >&2; exit 1; fi
if [[ ${1:-} == --age-recipient && $# == 2 ]]; then
    command -v age || { echo 'Install age with apt first.' >&2; exit 1; }
    suffix=.tar.gz.age
elif [[ ${1:-} == --local-unencrypted && $# == 1 ]]; then
    suffix=.tar.gz
else
    echo 'Usage: backup.sh --age-recipient age1... OR backup.sh --local-unencrypted' >&2; exit 2
fi
out=${BACKUP_DIR:-/var/backups/ai-platform}
install -d -m 0700 "$out"
work=$(mktemp -d "$out/.stage.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
stamp=$(date -u '+%Y%m%dT%H%M%SZ')
for db in wallet litellm identity; do
    scripts/dc exec -T -u postgres postgres pg_dump -U postgres -Fc "$db" > "$work/$db.pgdump"
    test -s "$work/$db.pgdump"
done
scripts/dc exec -T mongo sh -ec 'exec mongodump --quiet --username root --password "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --db LibreChat --gzip --archive' > "$work/chat.mongo.gz"
test -s "$work/chat.mongo.gz"
scripts/dc exec -T chat sh -ec 'cd /app; tar czf - data uploads client/public/images' > "$work/chat-files.tar.gz"
install -m 0600 .env "$work/project.env"
if [[ -f runtime/operator-models.json ]]; then
    install -m 0600 runtime/operator-models.json "$work/models.yaml"
else
    install -m 0600 config/models.yaml "$work/models.yaml"
fi
date -u '+%Y-%m-%d %H:%M:%S UTC' > "$work/backup-time.txt"
if [[ $suffix == .tar.gz.age ]]; then
    tar -C "$work" -czf - wallet.pgdump litellm.pgdump identity.pgdump chat.mongo.gz chat-files.tar.gz project.env models.yaml backup-time.txt \
      | age -r "$2" -o "$work/result$suffix"
else
    tar -C "$work" -czf "$work/result$suffix" wallet.pgdump litellm.pgdump identity.pgdump chat.mongo.gz chat-files.tar.gz project.env models.yaml backup-time.txt
    tar -tzf "$work/result$suffix"
fi
mv -T -- "$work/result$suffix" "$out/ai-platform-$stamp$suffix"
printf 'Backup: %s\n' "$out/ai-platform-$stamp$suffix"
