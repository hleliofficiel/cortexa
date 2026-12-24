# Ubuntu operations runbook

## Install from Git

On a dedicated Ubuntu Server host, follow the [DNS and firewall prerequisites](../README.md#install-on-ubuntu-server), then clone directly from GitHub. Use `sudo` for the clone so the files the installer relies on are root-owned.

```bash
cd /opt
sudo git clone https://github.com/hleliofficiel/cortexa.git
cd cortexa
sudo ./install.sh ai.example.com tls@example.com admin@example.com
```

Use your own public domain and email addresses. If Git is missing, run `sudo apt-get update && sudo apt-get install -y git` first. For an exact v1.0.0 checkout, add `--branch v1.0.0` to `git clone`. Internet access is required to get packages, images and upstream build dependencies. If `.env` already exists and you're retrying the same install, run `sudo ./install.sh` with no arguments.

## Common checks

- `sudo ./scripts/dc ps` shows service state. Investigate any unhealthy container before opening the site.
- `sudo ./scripts/dc logs --tail 100 SERVICE` for `edge`, `identity`, `native-admin`, `wallet`, `chat`, `litellm`, `postgres`, or `mongo`. Do not share logs without removing secrets, email addresses, account identifiers and prompt data. Docker JSON logs are rotated per service. The edge access log drops query strings; application logs and backups remain sensitive.
- `sudo ./scripts/smoke.sh` checks public status, path access and the Nginx syntax without model calls or spending. For port 80 issues, check DNS A and AAAA, security groups and other listeners (`sudo ss -ltnp`). For certificates, `sudo certbot certificates` and `sudo certbot renew --dry-run`. Save errors after redaction, not a full `docker compose config` dump.
- If chat cannot reach the SSO issuer, check that the domain is the only HTTPS name in `.env`, that the cert is valid, and that the internal Docker `app` network resolves it to `edge`. Do not “fix” this by relaxing JWT verification or pointing the browser at a second origin. Check `/auth/realms/ai/.well-known/openid-configuration` from a staging browser. Never use `curl -k` as a production workaround.
- If no model shows, check that `scripts/settings.py render` reports it enabled and the catalogue alias matches the key allowlist. Keys are not automatically granted newly added models. Revoke and issue a replacement if the allowlist must change. `/admin/` reads live Wallet model policy. If a model repeatedly returns no cost, leave it disabled until the price/response header is working with your pinned LiteLLM version.

## Updates and reconfiguration

Back up and verify an isolated restore before upgrading. Pin deliberate version changes in Compose (tag and digest) and review upstream changes before applying. Prior to reconfiguration, pause traffic and let in-flight generations finish; reconciling holds after an unexpected stop is a deliberate operation, not a deletion of ledger entries. Run `sudo ./scripts/update.sh --backup-complete` for the supplied configuration or `sudo ./scripts/apply.sh` for emergency local recovery or initial-development changes only. Routine provider and model changes are applied in `/admin/setup/`. The effective model catalog is generated under `runtime/operator-models.json` after the first panel change. A new JWT key, database password, OIDC client secret, Mongo credential encryption secret, LiteLLM salt or wallet token pepper cannot simply be edited in production: coordinate rotation in both systems, keep recovery copies, and expect some sessions/keys to be invalidated. Restore previous configuration only after considering database migrations; do not downgrade a changed database by changing a tag alone.

## Backups

1. Store backups on separate protected storage. For an encrypted export, install `age` then run `sudo ./scripts/backup.sh --age-recipient YOUR_AGE_PUBLIC_RECIPIENT`. The private age key should never be stored on this server. `--local-unencrypted` explicitly opts into a mode-0600 local archive and is for a tightly controlled staging restore, not off-host sharing.
2. The script backs up three PostgreSQL databases, the LibreChat MongoDB database, its data/uploads/images, `.env`, and the local model catalog. It uses a private temporary staging directory and removes it on exit. Individual DB dumps are consistent to their own timestamps, not one atomic multi-service snapshot; use a quiet window or quiesce user traffic for a disaster-recovery backup. It does not back up the Certbot private key or Docker engine state. Reserve space for staging plus the final dump, and use retention rules appropriate to your users and jurisdiction.
3. Test restoring to a separate staging host; never test against your source volumes. On staging only, place `project.env` back as `.env` with mode 0600 and restore `models.yaml` into the default `config/models.yaml` on the separate target (remove any stale generated staging catalog first, never touch the original host). Where necessary choose a staging hostname and TLS lineage; reconfigure Keycloak OIDC redirect URIs for the staging hostname after importing the identity dump. Disable automatic mail, invalidate restored sessions, and remove real provider keys/credentials from active staging runtime. Keep the original `.env` protected if you must later recover original encryption keys and revocations.
4. Start empty stores (not live users) with Compose. Restore while `chat`, `wallet`, `litellm`, `identity` and `edge` are stopped. Example commands, after creating the application DB roles and volumes with the installer/bootstrap and unpacking the backup into a local root-only directory:

   ```bash
   sudo ./scripts/dc stop chat wallet litellm identity edge native-admin
   sudo ./scripts/dc up -d --wait postgres mongo
   for db in wallet litellm identity; do
     sudo ./scripts/dc exec -T -u postgres postgres pg_restore \
       -U postgres --clean --if-exists --exit-on-error -d "$db" < "RECOVERY_DIR/$db.pgdump"
   done
   sudo ./scripts/dc exec -T mongo sh -ec 'exec mongorestore --drop --username root --password "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --nsInclude "LibreChat.*" --gzip --archive' < RECOVERY_DIR/chat.mongo.gz
   sudo ./scripts/dc run --rm --no-deps -T --entrypoint sh chat -ec 'tar xzf - -C /app' < RECOVERY_DIR/chat-files.tar.gz
   ```

   Only run these commands against a confirmed disposable target. As part of a disaster recovery, review old keys and `web_sessions`, reconcile captured provider spend and all open holds from the interruption, and invalidate or rotate restored access before reopening traffic. Schema changes or non-matching service versions may require a dedicated recovery procedure. A practical first restore should leave provider access off and check sample account IDs, ledger entries and chat data locally.

## Identity lifecycle

`sudo ./scripts/idp.sh list` lists identities and UUIDs. `create-verified USERNAME EMAIL` is for addresses you have manually verified; secure delivery of its temporary password is the operator's responsibility. When using SMTP enrollment, prefer verified invitation/sign-up rather than marking an unverified address as verified. `disable UUID` cuts wallet requests and disables Keycloak. `enable UUID` does both in the reverse order. Previously issued model keys can resume unless revoked. Revoke keys separately when disabling for a suspected compromise, rotate provider credentials within scope, and check any in-flight requests.

`delete UUID` first disables and pseudonymizes the wallet profile and revokes its keys at the Wallet gateway, then deletes the Keycloak identity. It preserves monetary history including audit identifiers and does not automatically erase LibreChat documents, LiteLLM records, or backups. Remove associated chat data with the native LibreChat user controls according to your retention rules and remove orphaned upstream virtual keys via the protected LiteLLM admin UI. Do not assign an old verified email to a new identity until you have verified that it will not attach to the prior LibreChat history. Treat actual erasure as a multi-system operation, not as one button.

## Reconciliation and operator safety

Use request status and proxy call ID in the Wallet dashboard. `review` means the app could not safely settle or refund. `reserved` older than ten minutes indicates an interrupted request that also needs review. Compare the recorded hold to LiteLLM's spend or provider billing before settling. Never treat a missing application response or missing spend log alone as proof of zero provider cost. Mark the evidence with a compact reference, not a secret or private prompt. When the verified charge exceeds the hold, stop using that model alias until ceilings and costs are confirmed; settle at most the reserved amount and book any provider overage separately. Always preserve the accounting trail.

## Control panel jobs

A queued setup or identity change is processed by `cortexa-reconcile.timer`. Check its state with `sudo systemctl status cortexa-reconcile.timer` and `sudo journalctl -u cortexa-reconcile.service -n 80`. The job status is shown in the setup or admin page. Applying can restart affected services. If it fails, review the reported phase and verify domain/TLS and local app state before trying again. Domain changes require the new DNS to already route here; confirm port 80 is publicly reachable. A failed automatic rollback requires local operator repair. Never expose the Docker socket to “fix” the queue.

### Upstream release check

Run `./scripts/update.sh --check` from the repository. It queries only the official GitHub latest-release endpoints, ignores prerelease and draft data, and reports version differences without making changes. A missing endpoint is not permission to install a prerelease. A rate limit or network failure means the comparison is unavailable, not that no update exists. Operators must stage and approve new pins; live deployments never follow floating tags.
