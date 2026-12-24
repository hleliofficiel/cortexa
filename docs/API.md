# API quick reference

## OpenAI-compatible API

Base URL: `https://your-domain/v1`. Use a virtual key from `/account/`, never a master or provider key. `GET /v1/models` lists only models allowed by your key and enabled in Wallet. `POST /v1/chat/completions` accepts OpenAI-style text messages and one choice. It supports buffered SSE for `stream:true`, not live token delivery. Requests with unsupported tools or multimodal options are rejected. Disable automatic retries in your SDK.

```bash
read -rsp 'Wallet virtual key: ' WALLET_KEY; printf '\n'
BASE=https://YOUR_DOMAIN
curl -fsS "$BASE/v1/models" -H "Authorization: Bearer $WALLET_KEY"
RUN_ID=$(cat /proc/sys/kernel/random/uuid)
curl -fsS "$BASE/v1/chat/completions" \
  -H "Authorization: Bearer $WALLET_KEY" \
  -H "Idempotency-Key: $RUN_ID" \
  -H 'Content-Type: application/json' \
  -d '{"model":"openai-luna","messages":[{"role":"user","content":"Say hello."}]}'
unset WALLET_KEY
```

Replace `openai-luna` if a different alias was enabled. A real completion can incur provider charges. `curl` expands the token into process arguments, so run on a trusted single-user machine or configure a client that reads directly from a secret store. An idempotency value may be up to 120 ASCII letters, digits, periods, underscores, colons or hyphens. A `402` means the hold exceeds balance or limits, `409` means duplicate or conflicting idempotency value, `429` means concurrency/rate limiting, and `502` can indicate a call left in review. Inspect `/account/` before retrying. A new ID starts a separate billable attempt if it is approved by the wallet.

## Wallet and admin HTTP APIs

These are authenticated browser session APIs, not bearer-token equivalents. Sign in through OIDC. GET `/account/api/wallet` includes the CSRF value. Changes require a same-origin browser `Origin`, valid session cookie, `Content-Type: application/json`, and `X-CSRF-Token`. USD inputs are decimal strings with at most six decimal places. Stored balances and usage amounts in JSON are microdollars; totals may be numeric strings. Dashboard lists show up to 100 recent rows per section (50 audit events); the complete retained ledger stays in PostgreSQL. Identity-provider creation and deletion are local operator actions, not public Wallet API calls.

| Method and path | Scope | Body or effect |
| --- | --- | --- |
| `GET /account/api/wallet` | User | Own balance, limits, keys, recent history and CSRF token |
| `POST /account/api/keys` | User | `{"label":"Laptop","models":["openai-luna"],"budget":"1.50"}`. Budget is optional and lifetime. The raw key is returned once. |
| `POST /account/api/keys/{key_uuid}/revoke` | Owner | Revoke at Wallet before asking LiteLLM to delete. An in-flight request can finish. |
| `GET /admin/api/overview?q=...` | Admin | Search users, costs, outstanding holds, model policy and audit |
| `GET /admin/api/users/{uuid}` | Admin | One account and its history |
| `POST /admin/api/users/{uuid}/adjust` | Admin | `{"delta":"2.00","memo":"Approved opening credit","idempotency_key":"credit-0001"}` |
| `POST /admin/api/users/{uuid}/configure` | Admin | `{"disabled":false,"daily":"3.00","monthly":"25.00"}`. Null or blank limit is unlimited. |
| `POST /admin/api/keys/{key_uuid}/revoke` | Admin | Revoke a tenant key |
| `POST /admin/api/users/{uuid}/requests/{request_uuid}/resolve` | Admin | `{"action":"settle","charge":"0.0042","memo":"Confirmed invoice entry"}` or `action: refund`; requires an age of ten minutes. Compare upstream evidence before writing. |
