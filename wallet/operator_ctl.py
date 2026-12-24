"""Local root-operated identity lifecycle and wallet tombstones."""
import os
import sys
from uuid import UUID

from ledger import Ledger


def run(action,sid):
    sid=str(UUID(sid))
    ledger=Ledger(os.environ['DATABASE_URL'])
    ledger.pool.open(wait=True,timeout=15)
    try:
        with ledger.pool.connection() as db:
            row=db.execute('SELECT id FROM accounts WHERE id=%s FOR UPDATE',(sid,)).fetchone()
            if not row:
                print('No wallet exists yet for this identity.')
                return
            if action=='delete':
                db.execute('DELETE FROM web_sessions WHERE account_id=%s',(sid,))
                db.execute('UPDATE api_keys SET revoked_at=COALESCE(revoked_at,now()) WHERE account_id=%s',(sid,))
                db.execute("UPDATE accounts SET username='Deleted user',email='',disabled=true WHERE id=%s",(sid,))
            else:
                db.execute('UPDATE accounts SET disabled=%s WHERE id=%s',(action=='disable',sid))
                if action=='disable':
                    db.execute('DELETE FROM web_sessions WHERE account_id=%s',(sid,))
            ledger.audit(db,'local-operator','account.'+action,sid)
        print('Wallet access updated; financial records were retained.')
    finally:
        ledger.pool.close()


if __name__=='__main__':
    if len(sys.argv)!=3 or sys.argv[1] not in ('enable','disable','delete'):
        raise SystemExit('Expected enable|disable|delete and an identity UUID')
    run(sys.argv[1],sys.argv[2])
