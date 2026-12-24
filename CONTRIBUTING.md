# Contributing to Cortexa

Thanks for taking time to improve Cortexa. Keep changes small, explain the user or operator problem they solve, and include the checks you ran.

## Project status

Cortexa is a staging candidate, not a production certification. The repository's README lists full container startup, public TLS and SSO, live provider billing, and restore as checks that still need staging verification. Do not use this project against production data or real users based only on the local test results.

## Before you start

- Check the existing issues and pull requests before starting a large change. Use the matching template for non-sensitive bug reports, feature requests, or conduct concerns.
- Follow [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) in repository spaces.
- Read `LICENSE` and `THIRD_PARTY.md` before copying or changing code. Do not change a dependency's license or remove its notices.
- Do not put provider credentials, account credentials, customer records, real logs, auth cookies, private keys, `.env` files, runtime data, or backups in a commit or public issue.
- Use test fixtures and a throwaway database. Never point a test at a live deployment.
- Do not include exploit details or secrets in an issue or pull request. Use the private vulnerability reporting route in `SECURITY.md`; do not put security details in public issues or pull requests.

## Set up a local test environment

The wallet container uses Python 3.12. From the repository root, create a virtual environment and install the wallet's pinned requirements plus pytest:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r wallet/requirements.txt pytest
```

The wallet tests run with pytest. If `TEST_POSTGRES_DSN` is unset, the PostgreSQL integration tests are skipped. To run them, create a fresh, disposable PostgreSQL database and set the variable to that database only:

```bash
export TEST_POSTGRES_DSN='postgresql://TEST_USER:TEST_PASSWORD@127.0.0.1/ai_wallet_test'
./scripts/test.sh
```

Do not use a production connection string. The tests use fixtures and a simulated upstream, not live model-provider requests. Do not run the host installer or update scripts against a live server as part of a pull request test.

## Make and test a change

Create a topic branch from `main` and keep the change focused:

```bash
git switch main
git pull --ff-only
git switch -c fix/short-description
```

Follow the surrounding code style. There is no repository-wide formatter or linter configuration, so do not add a new formatting tool solely to make a small change. Keep dependencies pinned and avoid adding a dependency unless the change needs it.

Before opening a pull request:

- Run `./scripts/test.sh` for wallet changes and report whether the PostgreSQL integration cases ran or were skipped.
- For changes to shell scripts, run `bash -n` on each changed script.
- For changes to Python files, run `python -m py_compile` on the changed modules.
- For configuration, Compose, setup, or deployment changes, describe the staging checks needed. Local tests do not prove that TLS, SSO, external billing, container startup, or restore works.
- Update documentation and tests when behavior changes.

## Open a pull request

Push your topic branch and open a pull request against `main`. Include:

- What changed and why.
- Any effect on access control, billing, secrets, setup, or operations.
- The exact commands you ran and their results.
- Any staging checks that remain undone.

Keep pull requests focused and easy to review. Do not force-push to `main`. Wait for the repository owner to review and merge the pull request; there is no automated rule that guarantees review.
