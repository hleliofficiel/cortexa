# Cortexa

![Cortexa: self-hosted AI, one wallet for chat and API](docs/cortexa-mark.svg)

![Staging candidate](https://img.shields.io/badge/status-staging%20candidate-CA8329) ![Ubuntu Server](https://img.shields.io/badge/host-Ubuntu%20Server-E95420) ![LibreChat v0.8.9](https://img.shields.io/badge/LibreChat-v0.8.9-369F87) ![Native LibreChat Admin v1.1.0](https://img.shields.io/badge/LibreChat%20Admin-v1.1.0-3F7578) ![LiteLLM v1.115.0](https://img.shields.io/badge/LiteLLM-v1.115.0-5274C6) ![38 local tests passed](https://img.shields.io/badge/local%20tests-38%20passed-278461) ![Proprietary original code](https://img.shields.io/badge/original%20code-proprietary-523A77)

**Run AI chat and an OpenAI-compatible API on your own Ubuntu server. Give each user one balance, whether they chat in the browser or call the API.**

[Install](#install-on-ubuntu-server) · [Architecture](docs/ARCHITECTURE.md) · [API reference](docs/API.md) · [Operations](docs/OPERATIONS.md) · [License](LICENSE)

> **Staging candidate, not a production certification.** The wallet tests, Compose validation, Nginx route checks and local UI previews ran. Full container startup, public TLS and SSO, live provider billing and restore still need staging verification.

## What you get

| Area | Included |
| --- | --- |
| Chat and models | LibreChat for users, the native LibreChat Admin Panel for chat administration, and LiteLLM for official provider APIs. |
| Wallet and API | One transactional wallet for both channels; reservations, settlement, refunds on known rejections, spending limits, per-user virtual keys and an audit trail. |
| Operator console | A six-step setup wizard for provider credentials, model policy, verified registration, the public domain and wallet defaults. No routine file edits for those settings. |
| Deployment | Ubuntu installer for Docker Compose, Nginx and Certbot; single-domain routing, private databases, plus update, backup and smoke-check scripts. |

The first hostname and a valid DNS record are needed before the setup wizard can use trusted HTTPS. Running the installer does not need a provider key. Start with verified email registration closed, and enable a model only after checking your provider's billing and availability.

## Services and routes

| URL | Function |
| --- | --- |
| `https://DOMAIN/` | LibreChat chat and SSO. LibreChat provides responsive light/dark chat. |
| `https://DOMAIN/account/` | Wallet balance, usage, ledger, virtual key creation and revocation. |
| `https://DOMAIN/admin/setup/` | Cortexa setup: provider credentials, models and markup, balance defaults, registration, canonical domain and optional alternate entry port. |
| `https://DOMAIN/admin/` | Wallet admin: search users, adjust balances, set usage limits, revoke keys, resolve holds, read model and audit info. |
| `https://DOMAIN/admin/librechat/` | LibreChat's native Admin Panel, with its own SSO and role checks behind the Wallet admin session. |
| `https://DOMAIN/superadmin/` | LiteLLM UI. Sign in to the Wallet as an admin, then use `proxy-operator` and `LITELLM_UI_PASSWORD`. |
| `https://DOMAIN/v1/` | Wallet-enforced model and text chat endpoints. Use a tenant's virtual key. |
| `https://DOMAIN/auth/realms/ai/` | Keycloak login, token and account routes for this realm. The Keycloak admin console and other realms are not internet-routed. |

Only Nginx publishes ports. Chat and external calls share the same ledger enforcement; LibreChat's native balance feature is not used, and LiteLLM spend tracking is not a replacement for this Wallet. PostgreSQL has distinct databases and login roles for each application. Redis is not required for this single-host configuration. See [Architecture](docs/ARCHITECTURE.md), [API reference](docs/API.md) and [Operations](docs/OPERATIONS.md).

## Install on Ubuntu Server

- Dedicated Ubuntu 22.04, 24.04 or 26.04 LTS host with `sudo` (test on staging first); plan for 4 CPU cores, 8 GB RAM, and at least 30 GB free disk as a starting point, not a sizing guarantee. Docker pulls and the upstream admin build require internet access.
- Point DNS A to the public IPv4 address. Add AAAA only if public IPv6 reaches this host. Open inbound TCP 80 and 443 in your host/cloud firewall, keep SSH limited to your own administration route, and ensure no existing service owns ports 80/443. Start with clean DNS and no intermediary proxy that interferes with ACME.
- Unzip the artifact into a private, persistent directory (for example `/opt/cortexa`), or transfer the extracted directory securely. Avoid a path shared with an existing unrelated Compose project. Do not run this installer over an existing unrelated host deployment or run `docker compose down -v` against live data.

```bash
sudo unzip /path/to/cortexa.zip -d /opt
cd /opt/cortexa
sudo chmod +x install.sh scripts/*
sudo ./install.sh ai.example.com tls@example.com admin@example.com
```

From a Git clone, enter the cloned directory instead of unzipping an archive, then run the same installer.

The installer generates a private `.env`, installs Docker Engine and Compose v2 where missing, installs Certbot, obtains the first certificate using webroot, starts the stack with health checks and installs a root-owned systemd timer that applies validated control-panel changes. Use a fresh root-owned project directory under `/opt`, never a deployment directory writable by unprivileged users. It does not change DNS, remove conflicting services, reset existing database volumes, or place secrets in logs by intent. An existing `.env` is preserved; rerun `sudo ./install.sh` without arguments. An existing certificate is reused as-is, and the installer's renewal hook reloads Nginx after successful renewal. For existing certificate lineages confirm `certbot certificates` and that renewal uses the correct webroot before relying on it.

**No provider is enabled initially.** Go to `/admin/setup/`, paste one or more official provider keys, choose enabled models and billing rules, and apply. The server checks the queue approximately every minute; restarts and certificate issuance can take longer. Keys are never echoed to the browser. Routine product changes don't require opening a file. `.env` and generated files are host-only runtime artifacts. Never share `.env`, `runtime/`, backups, operator credentials or unmasked screenshots. To check startup and logs:

```bash
sudo ./scripts/dc ps
sudo ./scripts/dc logs --tail 100 wallet chat identity litellm edge native-admin
sudo ./scripts/smoke.sh
```

### First sign-in and first chat

1. Sign in at `/account/login?next=setup` as `platform-operator` with the generated `PLATFORM_ADMIN_PASSWORD`. On a private server terminal, read just that one value, without printing the whole environment:

   ```bash
   sudo awk -F= '$1=="PLATFORM_ADMIN_PASSWORD" {print substr($0,index($0,"=")+1)}' .env
   ```

   Do not paste it into chat. Configure providers in the setup panel. Change it through your Keycloak account settings, plan MFA in Keycloak before inviting operators, and protect the separately generated `proxy-operator` UI password. `KC_BOOTSTRAP_PASSWORD` is for local Keycloak admin operations, not this login. Changing the seed password in `.env` after Keycloak has imported the realm does not update the existing account.
2. The Wallet profile is created the first time that identity signs into `/account/` or `/admin/`. The default starting credit is zero. Fund a small staging balance in `/admin/`, then in `/account/` create a test key with a small lifetime budget and only one model.
3. Sign into LibreChat at `/` with the same Keycloak identity. Select `Wallet Gateway` and paste your **virtual key** in LibreChat's user-key field, not the master key. The account page shows consumption for the same key alongside API requests. For non-streaming clients, setup is identical except they supply the key to `/v1` as a bearer token.
4. Using a real provider credential can incur charges. Set provider-project billing caps and use a single minimal request only when you choose to validate provider billing. See [API examples](docs/API.md).

### Accounts and models

- **Registration and users:** Closed by default. Add a manually verified account from `/admin/` with a temporary password, or enter authenticated STARTTLS SMTP settings and turn on verified self-signup from `/admin/setup/`. Confirm mail and verification on staging first. Per-user administration distinguishes immediate Wallet blocking from queued IdP disable/enable/deletion. Delete keeps the financial trail and does not erase old LibreChat messages; see [Operations](docs/OPERATIONS.md).
- **Models and pricing:** Set providers, model aliases, holds, markup and policy limits in `/admin/setup/`. The host renders matching configs to Wallet, LiteLLM and LibreChat. Key allowlists are per key. Billing uses the LiteLLM-reported cost plus the configured markup. The sample holds are not provider price quotes; verify cost ceilings with your provider. Markup is in basis points (1500 = 15%).
- **Domain and ports:** The first public hostname is an installer input because a trusted certificate must exist before typing credentials in a browser. Use `/admin/setup/` to switch to another domain after pointing DNS here. The primary website remains on HTTPS 443 and uses port 80 for ACME. You can add an extra TLS entry port (1024–65535) that sends users to the canonical HTTPS URL. Cortexa does not change DNS records, cloud firewalls, or let the web app run arbitrary host commands.
- **Unknown outcomes:** A timeout, missing cost, crash or above-hold result may make it unsafe to release a reservation. Use `/admin/` to reconcile old holds against the LiteLLM/provider billing evidence. An above-hold response is not returned to the user, and the wallet never charges more than it reserved. The provider may still have charged the operator. All operator adjustments and reconciliations should carry a reason.

## Keep Cortexa current

Run `./scripts/update.sh --check` from the repository to compare the checked-in versions with stable upstream releases. The Cortexa admin dashboard links to the upstream release notes. The check reports newer stable tags and never edits the installation. LibreChat v0.8.9 is an explicit staging pin: upstream marks it prerelease and does not currently return a stable release at its latest-release endpoint.

For an upgrade, review the release notes, pin the vetted image tag **and digest** (or commit for LibreChat Admin), and run the staging checklist. After checking a recoverable backup and pausing traffic, run `sudo ./scripts/update.sh --backup-complete`. It pulls and applies the pins you staged, not floating tags. That is how a vetted update reaches the users on your Cortexa host. See the [operations guide](docs/OPERATIONS.md) for rollback and hold reconciliation.

## Staging checklist before accepting users

1. Verify DNS, public HTTPS trust, the domain in certificate SANs, ACME renewal with `sudo certbot renew --dry-run`, and that `docker compose ps` shows only Nginx port bindings. Run `scripts/smoke.sh`. Test a real browser session for TLS redirects, provider callback URLs, Keycloak email verification and LiteLLM/LibreChat admin subpath asset loading. Confirm that a standard user cannot operate either admin UI.
2. Confirm the Keycloak SSO chain for regular users and admins from both `/` and `/account/`. View `/admin/librechat/` as an admin, including the panel's OIDC round trip; test `/superadmin/` with its separate credentials. Confirm a regular key gives `401`/`403` on non-tenant paths, an unlisted model is denied, and no master key is sent in browser requests.
3. Do one tiny chat and one tiny external API request using the same virtual key. Compare the wallet total, hold release and LiteLLM/provider recorded cost with markup. Check buffered text SSE in LibreChat and ordinary OpenAI SDK calls, including whether the SDK or LibreChat retries without a stable idempotency value. Close/reconnect the browser mid-request and check the hold. Verify known failures and one ambiguous failure on staging; never force unwanted provider spend.
4. Verify an unfunded wallet, wrong model, exhausted daily/monthly and per-key limits, duplicate request ID, and concurrent requests that together exceed the balance. Revoke the key and confirm it cannot call either channel. Disable a test user from the Wallet and IdP, then confirm new requests are blocked.
5. Take and restore a backup in isolation; verify retained users, chats, account histories and key revocation behavior. Review alerts, logs, retention policy, host updates, access controls and operator MFA. Do not treat a successful HTTP health check as financial readiness.

## Project layout and validation

- `docker-compose.yml`, `.env.example`, `.gitignore`, `config/`: service topology, reusable configuration and templates.
- `wallet/`: Flask portal, HTTP gateway, PostgreSQL schema and transactions, templates and startup dependencies. `scripts/reconcile_setup.py` reads encrypted admin jobs and only applies validated host settings; the web service has no Docker socket.
- `install.sh`; `scripts/`: install, Compose wrapper, apply, update, identity operations, backup and smoke checks.
- `docs/`; `tests/`: trust/billing design, operations, API, and functional tests.

### Executed checks
- The repository update checker passed six focused tests and a live read of the three upstream release endpoints. No images were pulled and no upgrade was deployed.

- Docker Compose v5.8.1 `config --quiet` and parsed Compose topology, using generated disposable config and a synthetic provider value. Only `edge` had published ports. YAML/JSON parsing, shell syntax and Python compilation were also run.
- Wallet tests: **38 passed** in the current suite, including tests on real local PostgreSQL 16.2 and an in-process simulated upstream. Tested behavior includes concurrent reservation and settlement, idempotency, verified rejection refunds, ambiguous/over-ceiling holds, UTC/budget limits, model restrictions, role and CSRF gates, and blocked revoked or disabled keys.
- The Nginx 1.30.9 binary from the pinned image accepted the config with local paths/ports and a disposable certificate. A local mock-upstream check passed 12 route/status cases, including redirects, ACME file routing, denied external Keycloak admin access and both guarded console prefixes. This is not public TLS issuance, WebSocket, Docker DNS, or real login validation.

- Chromium on local fixture pages rendered the dark mobile account view and light admin screens, and verified the setup wizard could advance through six steps, present the confirmation page and navigate back. This did not submit a real host change.

### Not yet executed

Full Docker Engine build and `up --wait`, DNS and a real Certbot journey, Keycloak email and OIDC end-to-end, actual web chat and both upstream admin UI sessions, real provider metering, restore, and a production security/performance review. Features intentionally outside this build: automated card payments/top-ups, taxes/invoices, image/audio/tools/RAG/embeddings, true token streaming, high availability, and automated cross-application historical deletion. Text chat emits SSE after billing settles. Provider and model setup is editable in Cortexa. Browser-driven host reconciliation and certificate rotation also need staging validation.

Reproduce the local tests with the following commands. Use a **fresh throwaway** PostgreSQL database, never point `TEST_POSTGRES_DSN` at production. Without that variable only pure unit tests execute and the integration cases are skipped.

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r wallet/requirements.txt pytest
export TEST_POSTGRES_DSN='postgresql://YOUR_TEST_ROLE:YOUR_TEST_PASSWORD@127.0.0.1/ai_wallet_test'
./scripts/test.sh
```

### Upstream references checked

- [LibreChat v0.8.9 release](https://github.com/LibreChat-AI/LibreChat/releases/tag/v0.8.9), upstream labels it a pre-release in GitHub metadata; pinned and requires staging. [LibreChat custom OpenAI-compatible endpoint and `user_provided` configuration](https://www.librechat.ai/docs/configuration/librechat_yaml/object_structure/custom_endpoint), [LiteLLM custom endpoint example](https://www.librechat.ai/docs/configuration/librechat_yaml/ai_endpoints/litellm), [OIDC guide](https://www.librechat.ai/docs/configuration/authentication/OAuth2-OIDC).
- [Native LibreChat Admin v1.1.0](https://github.com/LibreChat-AI/admin-panel/releases/tag/v1.1.0), [pinned code and subpath setup](https://github.com/LibreChat-AI/admin-panel/commit/2d03f110bde2dd1d3bd6c38f4e5e06da912981c4).
- [LiteLLM v1.115.0](https://github.com/BerriAI/litellm/releases/tag/v1.115.0), [Docker quick start](https://docs.litellm.ai/docs/proxy/docker_quick_start), [root path](https://docs.litellm.ai/docs/proxy/custom_root_ui), [virtual keys](https://docs.litellm.ai/docs/proxy/virtual_keys), and [response cost headers](https://docs.litellm.ai/docs/proxy/response_headers).
- [Keycloak 26.8.4](https://github.com/keycloak/keycloak/releases/tag/26.8.4), [reverse proxy routes](https://www.keycloak.org/server/reverseproxy), [realm import](https://www.keycloak.org/server/importExport), [Docker's Ubuntu installer guidance](https://docs.docker.com/engine/install/ubuntu/).

## License and commercial distribution

Cortexa’s original code uses a proprietary [notice](LICENSE); the applicable rights holder can issue commercial terms or relicense its own components later. Upstream components keep their own licenses, including LibreChat Admin’s AGPL license. Review the intended hosted or redistributed product with counsel, including provider terms and name clearance. See [third-party notices](THIRD_PARTY.md), [security policy](SECURITY.md), [changelog](CHANGELOG.md), and [roadmap](ROADMAP.md).

Provider catalog references: [GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna), [Claude Haiku 5.5](https://platform.claude.com/docs/en/models/haiku-5-5/migration-guide), [Gemini model catalog](https://ai.google.dev/gemini-api/docs/models?authuser=2), [the pinned LiteLLM pricing/model map](https://raw.githubusercontent.com/BerriAI/litellm/v1.115.0/model_prices_and_context_window.json). Account availability and metering still need explicit provider checks.

## Acknowledgments

Thank you to the [LibreChat](https://github.com/LibreChat-AI/LibreChat) team and contributors for building the chat experience, to the [LibreChat Admin Panel](https://github.com/LibreChat-AI/admin-panel) contributors for its native tools, and to the [LiteLLM](https://github.com/BerriAI/litellm) community for making many model providers accessible through one interface. Cortexa builds on your work.
