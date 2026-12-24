#!/usr/bin/env bash
set -Eeuo pipefail
psql -v ON_ERROR_STOP=1 -U postgres -d postgres \
  -v wallet_pw="$WALLET_DB_PASSWORD" -v lite_pw="$LITELLM_DB_PASSWORD" -v identity_pw="$KEYCLOAK_DB_PASSWORD" <<'SQL'
CREATE ROLE wallet LOGIN PASSWORD :'wallet_pw';
CREATE ROLE litellm LOGIN PASSWORD :'lite_pw';
CREATE ROLE identity LOGIN PASSWORD :'identity_pw';
CREATE DATABASE wallet OWNER wallet;
CREATE DATABASE litellm OWNER litellm;
CREATE DATABASE identity OWNER identity;
REVOKE CONNECT, TEMPORARY ON DATABASE wallet,litellm,identity,postgres,template1 FROM PUBLIC;
GRANT CONNECT,TEMPORARY ON DATABASE wallet TO wallet;
GRANT CONNECT,TEMPORARY ON DATABASE litellm TO litellm;
GRANT CONNECT,TEMPORARY ON DATABASE identity TO identity;
SQL
