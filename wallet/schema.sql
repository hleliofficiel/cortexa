CREATE TABLE IF NOT EXISTS accounts (
  id text PRIMARY KEY,
  username text NOT NULL,
  email text NOT NULL,
  disabled boolean NOT NULL DEFAULT false,
  available bigint NOT NULL CHECK (available >= 0 AND available <= 1000000000000000),
  held bigint NOT NULL DEFAULT 0 CHECK (held >= 0 AND held <= 1000000000000000),
  daily_limit bigint CHECK (daily_limit >= 0),
  monthly_limit bigint CHECK (monthly_limit >= 0),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS api_keys (
  id uuid PRIMARY KEY,
  account_id text NOT NULL REFERENCES accounts(id),
  token_mac text UNIQUE NOT NULL,
  proxy_token_hash text NOT NULL,
  label text NOT NULL,
  allowed_models text[] NOT NULL,
  budget bigint CHECK (budget >= 0),
  revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS api_keys_account ON api_keys(account_id);
CREATE TABLE IF NOT EXISTS requests (
  id uuid PRIMARY KEY,
  account_id text NOT NULL REFERENCES accounts(id),
  key_id uuid NOT NULL REFERENCES api_keys(id),
  idem text NOT NULL,
  fingerprint text NOT NULL,
  model text NOT NULL,
  hold bigint NOT NULL CHECK (hold > 0),
  billed bigint CHECK (billed >= 0 AND billed <= hold),
  provider_cost bigint CHECK (provider_cost >= 0),
  proxy_call_id text,
  markup_bps integer NOT NULL CHECK (markup_bps >= 0),
  status text NOT NULL CHECK (status IN ('reserved','review','settled','refunded')),
  reason text,
  created_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz,
  UNIQUE(key_id,idem)
);
ALTER TABLE requests ADD COLUMN IF NOT EXISTS input_tokens bigint CHECK (input_tokens >= 0);
ALTER TABLE requests ADD COLUMN IF NOT EXISTS output_tokens bigint CHECK (output_tokens >= 0);
CREATE INDEX IF NOT EXISTS requests_account_time ON requests(account_id,created_at DESC);
CREATE INDEX IF NOT EXISTS requests_key ON requests(key_id);
CREATE TABLE IF NOT EXISTS ledger (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  account_id text NOT NULL REFERENCES accounts(id),
  request_id uuid REFERENCES requests(id),
  action text NOT NULL CHECK (action IN ('initial','adjust','reserve','settle','refund')),
  delta_available bigint NOT NULL,
  delta_held bigint NOT NULL,
  available_after bigint NOT NULL,
  held_after bigint NOT NULL,
  actor text NOT NULL,
  idem text,
  memo text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(request_id,action),
  UNIQUE(account_id,action,idem)
);
CREATE INDEX IF NOT EXISTS ledger_account ON ledger(account_id,id DESC);
CREATE TABLE IF NOT EXISTS audit (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  actor text NOT NULL,
  action text NOT NULL,
  subject text NOT NULL,
  detail text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS web_sessions (
  digest text PRIMARY KEY,
  account_id text NOT NULL REFERENCES accounts(id),
  csrf text NOT NULL,
  is_admin boolean NOT NULL,
  expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS web_sessions_expiry ON web_sessions(expires_at);
CREATE TABLE IF NOT EXISTS setup_jobs (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  actor text NOT NULL,
  configuration jsonb NOT NULL,
  encrypted_changes text,
  status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','applied','failed')),
  note text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS setup_single_queue ON setup_jobs((true)) WHERE status='queued';
