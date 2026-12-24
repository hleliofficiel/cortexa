# Changelog

## v1.0.0

- Install from a direct Git clone on Ubuntu. No release archive or permission changes are needed.

- Single-domain LibreChat and LiteLLM stack with separate administration routes and Keycloak OIDC.
- PostgreSQL wallet reservations, cost settlement, idempotency, audited adjustments and shared enforcement for chat and API keys.
- Cortexa account and admin UI with model configuration, deployment setup and local application queue.
- Ubuntu installer, smoke checks, backup and recovery runbook, and local wallet tests.
- Before a public deployment, validate full Docker startup, TLS and certificate rotation, SSO, live provider billing, and backup restore on a staging host.
