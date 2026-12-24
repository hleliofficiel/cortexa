# Cortexa security policy

Use GitHub's private vulnerability reporting for this repository. Start from the [Security tab](https://github.com/hleliofficiel/cortexa/security) and use its private reporting flow. Do not send suspected vulnerabilities in public issues or pull requests. Include the affected version and component, impact, and safe reproduction notes. Redact auth cookies, API keys, and personal data.

Do not run Cortexa as a public paid service before completing the [staging checklist](README.md#staging-checklist-before-accepting-users). Maintain host updates, admin MFA, a secret-rotation plan, a verified restore, provider budgets and private logging. The web service has no Docker socket or root mount. Its admin-only setup queue is strictly validated again by a local root-owned worker; only trusted platform operators should receive this role. The two upstream admin interfaces are privileged surfaces with their own authentication requirements, not public APIs.

If a credential is disclosed, revoke/rotate it through the owning platform, invalidate affected sessions or virtual keys, and inspect spend and audit logs. Treat old backups and manually reloaded configurations as potentially restoring revoked access. Do not rotate encryption keys or the wallet token pepper without planning the effect on saved credentials or key lookup.
