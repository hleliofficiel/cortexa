# Cortexa security policy

**Do not post credentials, customer records, exploit details, or payment data in a public issue.** Contact the repository owner through a private channel, or use the repository's private vulnerability reporting when the owner enables it. Include affected version, component, impact and safe reproduction notes that do not target someone else's deployment. Redact auth cookies, API keys and personal data.

The initial release is a staging candidate. Do not run it as a public paid service before completing the staging checklist. Maintain host updates, admin MFA, a secret-rotation plan, a verified restore, provider budgets and private logging. The web service has no Docker socket or root mount. Its admin-only setup queue is strictly validated again by a local root-owned worker; only trusted platform operators should receive this role. The two upstream admin interfaces are privileged surfaces with their own authentication requirements, not public APIs.

If a credential is disclosed, revoke/rotate it through the owning platform, invalidate affected sessions or virtual keys, and inspect spend and audit logs. Treat old backups and manually reloaded configurations as potentially restoring revoked access. Do not rotate encryption keys or the wallet token pepper without planning the effect on saved credentials or key lookup.
