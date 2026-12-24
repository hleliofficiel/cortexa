"""Called via a local Docker exec by the host reconciler, not callable over HTTP."""
import json
import os
import sys
from ledger import Ledger
from setup_portal import codec


def process():
    ledger=Ledger(os.environ['DATABASE_URL'])
    ledger.pool.open(wait=True,timeout=10)
    try:
        with ledger.pool.connection() as db:
            if sys.argv[1:]==['next']:
                row=db.execute('''SELECT id,configuration,encrypted_changes FROM setup_jobs
                                  WHERE status='queued' ORDER BY id LIMIT 1''').fetchone()
                if row:
                    data=row.pop('encrypted_changes')
                    row['changes']=json.loads(codec().decrypt(data.encode())) if data else {}
                print(json.dumps(row))
            elif len(sys.argv)==4 and sys.argv[1] in ('applied','failed'):
                job=int(sys.argv[2]); state=sys.argv[1]; note=sys.argv[3][:240]
                db.execute('''UPDATE setup_jobs SET status=%s,note=%s,encrypted_changes=NULL,finished_at=now()
                              WHERE id=%s AND status='queued' ''',(state,note,job))
                ledger.audit(db,'host','setup.'+state,job,note)
            else:
                raise SystemExit('Expected next or applied|failed JOB NOTE')
    finally:
        ledger.pool.close()

if __name__=='__main__': process()
