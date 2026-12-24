# Third-party components

Cortexa's original files are subject to [LICENSE](LICENSE). This project invokes or pulls independent upstream projects; it does not bundle their container images, their source tree, or provider software in the source ZIP. Upstream rights and notices remain unchanged. Review the exact version's license and dependencies before redistribution, commercial hosting, or offering a modified product. This table or the proprietary project notice does not relicense an upstream component.

| Component | License / terms to inspect |
| --- | --- |
| LibreChat and LibreChat Admin Panel | Review separate repositories: [LibreChat (MIT)](https://github.com/LibreChat-AI/LibreChat/blob/main/LICENSE), [Admin Panel (AGPL-3.0)](https://github.com/LibreChat-AI/admin-panel/blob/main/LICENSE). Review AGPL obligations separately, including any source availability obligations that apply to modifications or distribution. |
| LiteLLM | Review the upstream [LiteLLM repository](https://github.com/BerriAI/litellm) and the scope of any enterprise features. This deployment uses the documented proxy and virtual key features. |
| Keycloak, PostgreSQL, MongoDB, Nginx | [Keycloak](https://github.com/keycloak/keycloak), [PostgreSQL](https://www.postgresql.org/about/licence/), [MongoDB Server SSPL](https://www.mongodb.com/licensing/server-side-public-license), [Nginx](https://nginx.org/LICENSE). Do not assume a single permissive license covers the full stack. |
| Wallet Python packages | Each distribution in [`wallet/requirements.txt`](wallet/requirements.txt) includes its own licensing metadata and notices. |
| Model providers | External APIs are used with the deploying operator's own official credentials. Their commercial terms, limits, pricing and acceptable-use rules apply independently. |

Before selling a hosted or redistributed deployment, confirm who owns the first-party files, clear the product name and branding for your intended markets, and complete a dependency/license and provider terms review.
