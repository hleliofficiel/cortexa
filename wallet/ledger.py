"""Transactions locking the account first serialize all monetary actions per account."""
from pathlib import Path
from uuid import uuid4
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

CAP = 10**15


class Denied(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message
        super().__init__(message)


class Ledger:
    def __init__(self, dsn):
        self.pool = ConnectionPool(dsn, min_size=1, max_size=10, timeout=5,
                                   kwargs={'row_factory': dict_row,'options':'-c timezone=UTC'}, open=False)

    def start(self):
        self.pool.open(wait=True, timeout=20)
        with self.pool.connection() as db:
            db.execute('SELECT pg_advisory_xact_lock(2130073021)')
            db.execute(Path(__file__).with_name('schema.sql').read_text())

    @staticmethod
    def event(db, account, action, da, dh, actor, request=None, idem=None, memo=''):
        db.execute('''INSERT INTO ledger(account_id,request_id,action,delta_available,
                   delta_held,available_after,held_after,actor,idem,memo)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                   (account['id'], request, action, da, dh, account['available'],
                    account['held'], actor, idem, memo))

    @staticmethod
    def audit(db, actor, action, subject, detail=''):
        db.execute('INSERT INTO audit(actor,action,subject,detail) VALUES (%s,%s,%s,%s)',
                   (actor, action, str(subject), detail))

    def onboard(self, sid, username, email, initial, daily, monthly):
        with self.pool.connection() as db:
            row = db.execute('''INSERT INTO accounts(id,username,email,available,daily_limit,monthly_limit)
                VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING RETURNING *''',
                (sid, username, email, initial, daily, monthly)).fetchone()
            if row:
                self.event(db, row, 'initial', initial, 0, 'system')
                return row
            return db.execute('''UPDATE accounts SET username=%s,email=%s WHERE id=%s
                RETURNING *''', (username, email, sid)).fetchone()

    @staticmethod
    def lock(db, sid):
        row = db.execute('SELECT * FROM accounts WHERE id=%s FOR UPDATE', (sid,)).fetchone()
        if not row:
            raise Denied(404, 'Account not found')
        return row

    @staticmethod
    def alter(db, sid, da, dh):
        return db.execute('''UPDATE accounts SET available=available+%s, held=held+%s
                          WHERE id=%s RETURNING *''', (da, dh, sid)).fetchone()

    def authenticate(self, mac):
        with self.pool.connection() as db:
            row = db.execute('''SELECT k.* FROM api_keys k JOIN accounts a ON a.id=k.account_id
                WHERE k.token_mac=%s AND k.revoked_at IS NULL AND NOT a.disabled''', (mac,)).fetchone()
        if not row:
            raise Denied(401, 'Invalid or disabled API key')
        return row

    def add_key(self, sid, mac, proxy_hash, label, models, budget):
        key_id = uuid4()
        with self.pool.connection() as db:
            if self.lock(db, sid)['disabled']:
                raise Denied(403, 'Account disabled')
            count = db.execute('''SELECT count(*) AS n FROM api_keys WHERE account_id=%s
                                      AND revoked_at IS NULL''', (sid,)).fetchone()['n']
            if count >= 12:
                raise Denied(409, 'Revoke a key before creating another (max 12)')
            db.execute('''INSERT INTO api_keys(id,account_id,token_mac,proxy_token_hash,label,allowed_models,budget)
                       VALUES (%s,%s,%s,%s,%s,%s,%s)''', (key_id,sid,mac,proxy_hash,label,models,budget))
            self.audit(db,sid,'key.create',key_id,label)
        return key_id

    def revoke(self, actor, key_id, admin=False):
        with self.pool.connection() as db:
            key = db.execute('SELECT * FROM api_keys WHERE id=%s', (key_id,)).fetchone()
            if not key or (not admin and key['account_id'] != actor):
                raise Denied(404, 'Key not found')
            self.lock(db,key['account_id'])
            if db.execute('''UPDATE api_keys SET revoked_at=now() WHERE id=%s
                          AND revoked_at IS NULL RETURNING id''', (key_id,)).fetchone():
                self.audit(db,actor,'key.revoke',key_id)
            return key['proxy_token_hash']

    def reserve(self, key, idem, fingerprint, model, amount, markup_bps):
        if not 0 < amount <= CAP or not 0 <= markup_bps <= 100000:
            raise ValueError('Invalid reserve configuration')
        sid = key['account_id']
        with self.pool.connection() as db:
            acc = self.lock(db,sid)
            current = db.execute('SELECT * FROM api_keys WHERE id=%s FOR UPDATE', (key['id'],)).fetchone()
            if acc['disabled'] or not current or current['revoked_at'] is not None:
                raise Denied(403, 'Account or key disabled')
            if model not in current['allowed_models']:
                raise Denied(403, 'Model not permitted on this key')
            old = db.execute('SELECT id,fingerprint,status FROM requests WHERE key_id=%s AND idem=%s',
                             (key['id'],idem)).fetchone()
            if old:
                if old['fingerprint'] != fingerprint:
                    raise Denied(409, 'Idempotency key was used with a different request body')
                raise Denied(409, f"Duplicate request {old['id']} ({old['status']}); not sent again")
            active=db.execute("SELECT count(*) AS n FROM requests WHERE account_id=%s AND status='reserved'", (sid,)).fetchone()['n']
            if active>=4:
                raise Denied(429,'Too many active reservations; finish or reconcile previous requests')
            if acc['available'] < amount:
                raise Denied(402, 'Insufficient available balance for the request hold')
            # Unsettled holds count in every current limit, including after a UTC boundary.
            totals = db.execute('''SELECT
              COALESCE(SUM(CASE WHEN status IN ('reserved','review') THEN hold WHEN
                finished_at >= date_trunc('day', now(), 'UTC') THEN billed ELSE 0 END),0) AS daily,
              COALESCE(SUM(CASE WHEN status IN ('reserved','review') THEN hold WHEN
                finished_at >= date_trunc('month', now(), 'UTC') THEN billed ELSE 0 END),0) AS monthly,
              COALESCE(SUM(CASE WHEN status IN ('reserved','review') THEN hold ELSE billed END)
                FILTER (WHERE key_id=%s),0) AS key_spend
              FROM requests WHERE account_id=%s AND (key_id=%s OR status IN ('reserved','review')
                       OR finished_at >= date_trunc('month', now(), 'UTC'))''',
               (key['id'],sid,key['id'])).fetchone()
            for name, value, limit in (('daily',totals['daily'],acc['daily_limit']),
                              ('monthly',totals['monthly'],acc['monthly_limit']),
                              ('key lifetime',totals['key_spend'],current['budget'])):
                if limit is not None and value+amount > limit:
                    raise Denied(402,f'The {name} limit cannot cover this hold')
            rid = uuid4()
            db.execute('''INSERT INTO requests(id,account_id,key_id,idem,fingerprint,model,hold,markup_bps,status)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'reserved')''',
                       (rid,sid,key['id'],idem,fingerprint,model,amount,markup_bps))
            acc = self.alter(db,sid,-amount,amount)
            self.event(db,acc,'reserve',-amount,amount,str(key['id']),rid)
        return rid

    def review(self, rid, sid, reason, proxy_call_id=None, cost=None):
        with self.pool.connection() as db:
            self.lock(db,sid)
            db.execute('''UPDATE requests SET status='review',reason=%s,proxy_call_id=%s,provider_cost=%s
                       WHERE id=%s AND account_id=%s AND status='reserved' ''',
                       (reason,proxy_call_id,cost,rid,sid))
            self.audit(db,'system','request.review',rid,reason)

    def finish(self, rid, sid, billed, cost, reason, *, actor='system', refund=False, call_id=None, usage=None):
        with self.pool.connection() as db:
            acc = self.lock(db,sid)
            r = db.execute('''SELECT *, now()-created_at > interval '10 minutes' AS stale
                FROM requests WHERE id=%s AND account_id=%s FOR UPDATE''', (rid,sid)).fetchone()
            if not r:
                raise Denied(404,'Request not found')
            if r['status'] in ('settled','refunded'):
                return r
            if actor != 'system' and (not r['stale'] or r['status'] not in ('review','reserved')):
                raise Denied(409,'Wait ten minutes from reservation before resolving a hold')
            if not 0 <= billed <= r['hold'] or (refund and billed != 0):
                raise Denied(422,'Charge exceeds reserved amount')
            st = 'refunded' if refund else 'settled'
            release = r['hold']-billed
            usage=usage or {}
            def count(name):
                n=usage.get(name)
                return n if type(n) is int and 0<=n<=CAP else None
            row = db.execute('''UPDATE requests SET status=%s,billed=%s,provider_cost=COALESCE(%s,provider_cost),
                         reason=%s,proxy_call_id=COALESCE(%s,proxy_call_id),finished_at=now(),
                         input_tokens=COALESCE(%s,input_tokens),output_tokens=COALESCE(%s,output_tokens)
                         WHERE id=%s RETURNING *''', (st,billed,cost,reason,call_id,
                         count('prompt_tokens'),count('completion_tokens'),rid)).fetchone()
            acc = self.alter(db,sid,release,-r['hold'])
            self.event(db,acc,'refund' if refund else 'settle',release,-r['hold'],actor,rid,memo=reason)
            if actor != 'system':
                self.audit(db,actor,'request.resolve',rid,reason)
            return row

    def adjust(self, actor, sid, delta, idem, memo):
        with self.pool.connection() as db:
            acc = self.lock(db,sid)
            prior = db.execute('''SELECT delta_available,memo FROM ledger WHERE account_id=%s
                AND action='adjust' AND idem=%s''',(sid,idem)).fetchone()
            if prior:
                if (prior['delta_available'],prior['memo']) != (delta,memo):
                    raise Denied(409,'Adjustment ID was already used with different values')
                return acc
            if not 0 <= acc['available']+delta <= CAP-acc['held']:
                raise Denied(422,'Adjustment outside balance bounds')
            acc = self.alter(db,sid,delta,0)
            self.event(db,acc,'adjust',delta,0,actor,idem=idem,memo=memo)
            self.audit(db,actor,'wallet.adjust',sid,memo)
            return acc

    def configure(self, actor, sid, disabled, daily, monthly):
        if actor == sid and disabled:
            raise Denied(422,'Cannot disable your own account')
        with self.pool.connection() as db:
            self.lock(db,sid)
            db.execute('''UPDATE accounts SET disabled=%s,daily_limit=%s,monthly_limit=%s
                          WHERE id=%s''',(disabled,daily,monthly,sid))
            if disabled:
                db.execute('DELETE FROM web_sessions WHERE account_id=%s',(sid,))
            self.audit(db,actor,'account.configure',sid,f'disabled={disabled}; day={daily}; month={monthly}')
