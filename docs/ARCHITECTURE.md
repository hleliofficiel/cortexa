# Architecture and trust boundaries

```
Public browser / OpenAI-compatible client             ADMIN browser
                     | TLS                                   | TLS + operator role
                     v                                       v
                  Nginx :443 (only published service)
   /                   /account/  /admin/   /v1/          /superadmin/
   |                      |         |         |                 |
   v                      +---------+---------v                 |
LibreChat -- per-user virtual key -> Wallet gateway ------------+--[private network]--> LiteLLM -> official providers
   |                                  |                            private management/Prisma DB     OpenAI / Anthropic / Google
   v                                  v
MongoDB (private)                 PostgreSQL (private)
                                  DBs: wallet, litellm, identity
            /auth/realms/ai/ ---> Keycloak (OIDC)
            /admin/librechat/ --> Native LibreChat Admin --> LibreChat admin API
```

Nginx also publishes port 80 only for the HTTPS redirect and ACME HTTP challenge. Within the `app` Docker network, the domain resolves to Nginx. This lets LibreChat and Wallet discover Keycloak at the same HTTPS issuer the browser uses without depending on public IP hairpin routing. All traffic to the text chat endpoint from a tenant key must terminate at Wallet first. No default network has `network_mode: host`. The proxy's two allowed callers are the Wallet service and the edge console path, which is gated by a Wallet admin session and a separate LiteLLM login. The operator is trusted and can incur provider costs through privileged channels. Keep proxy, identity admin and database ports unexposed, and do not add independent provider endpoints in LibreChat.

## Accounts and credentials

Keycloak is the identity and password authority. LibreChat and Wallet are distinct confidential OIDC clients with exact callback URLs. A verified Keycloak subject is the immutable Wallet identity; the `platform-admin` realm role is added to ID tokens under `wallet_roles`. Wallet uses a secure, HTTP-only cookie with a server-side session, CSRF tokens and an Origin check for mutations; admin sessions last up to 30 minutes. The standard LibreChat registration page is disabled so a second, unsynced account cannot be created. On an existing session, disabling Wallet access takes effect at the next model request. Disabling the identity stops new SSO; already-issued LibreChat JWTs may remain active for non-billing functions until they expire. Close both sides with `scripts/idp.sh disable` when disabling an identity.

LiteLLM generates each actual virtual key. Wallet holds an HMAC for lookup and LiteLLM's SHA-256 digest for revocation, never the original bearer value. A raw key is returned once; users may enter it into LibreChat's protected custom endpoint credential store. The Wallet master credential is server-only. The pinned LiteLLM login code issues a separate dashboard key after the operator signs in with a dedicated UI password; the operator must never use the master key as the UI password. Unmapped LiteLLM virtual keys and the master key have no tenant wallet and are rejected by `/v1/`. A database disaster restore can restore old active keys or sessions; invalidate and reconcile before reopening traffic.

## Charging and limits

- Credits are integers in millionths of one US dollar. All ledger writes for an account acquire the same PostgreSQL row lock, so changes and checks are serialized across both channels and all of that user's keys. The available and held amounts are nonnegative.
- First, validate identity, account status, allowed model, input/output size and concurrency. Reserve the configured maximum against available balance, daily and monthly UTC limits and the key's lifetime budget. A pending hold counts until finished even across a new day or month. The monetary changes, immutable operation event and request record commit together before the call can start.
- Call only the configured LiteLLM server. Send text with a capped output request and without forwarded provider overrides or user-supplied URLs. No automated retry of a provider request from the gateway.
- Settle on a positive, parseable `x-litellm-response-cost` from LiteLLM, plus the model markup. A model can explicitly opt in to known zero-cost usage. The wallet rounds the charge up to the nearest microdollar. On known validation/authorization rejections without cost, refund the hold. The account never goes negative or pays more than the hold. If metered actual exceeds the hold, stop and require operator review; the provider might already have charged the operator more, which is why provider-side budgets and conservative caps are necessary.
- For timeout, malformed/unknown cost, server failure or overage, keep the hold and mark it for review. A hard crash can leave a `reserved` row; absence of an answer does not prove the provider didn't bill. Use the wallet request UUID and LiteLLM call ID, when available, to compare the provider's billing data and proxy spend log before resolving an old reservation. Resolution never charges more than the hold and is locked/idempotent. Do not auto-refund ambiguous holds.
- The public API accepts an optional `Idempotency-Key`. The same key + value cannot dispatch twice; a replay returns HTTP 409 with status instead of re-serving a stored answer. Without a caller-supplied value, each request is a new action; resubmitting or using an SDK with automatic retries can create a separate hold. Set client retry count to zero and provide a stable `Idempotency-Key` for retries you control. LibreChat's end-to-end retry behavior must be verified on staging.
- For streaming clients Wallet requests a non-streaming LiteLLM result to get the final cost header, settles it, and then emits OpenAI-shaped SSE frames. This is compatible by design, but is not live token streaming and won't show tokens until billing settles. No response body is retained by Wallet. LibreChat has its own conversation history.

## Configuration model

`config/models.yaml` seeds the first-run catalog and wallet pricing policy. After setup, `/admin/setup/` writes a validated desired configuration job to PostgreSQL and encrypts pending credential changes with a host-generated key. A root-owned systemd service, not the web container, reads queued jobs locally, validates them independently, generates runtime files and restarts only the approved services. Changing the public domain also requires valid DNS, Certbot issuance, and a refresh of Keycloak's allowed callback URLs. An optional additional TLS entry port redirects to the canonical port 443. The web service cannot run arbitrary host commands, write runtime config files, or talk to Docker.

Admin can read the effective model decisions. Use Cortexa setup for user-facing changes; editing LiteLLM alone cannot add models to Wallet's allowlist. Built-in payments, PCI processing, invoices, taxes, raw provider passthrough, streaming-before-settlement, tools, file/RAG, embeddings and image routes are intentionally outside this release. Redis is not required: the services use PostgreSQL for consistent state, and use no Redis-dependent features.
