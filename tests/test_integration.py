"""Real PostgreSQL integration with a simulated upstream, not a provider test."""
from concurrent.futures import ThreadPoolExecutor
import importlib
import json
import os
from uuid import uuid4

import httpx
import pytest

from ledger import Denied

TOKEN='sk-test-only-virtual-key-00001'
MODEL='demo'
BODY={'model':MODEL,'messages':[{'role':'user','content':'Hello'}]}
SESSION='x'*43
ACTOR='threaded-test-operator'


@pytest.fixture(scope='module')
def appmod(tmp_path_factory):
    dsn=os.environ.get('TEST_POSTGRES_DSN')
    if not dsn:
        pytest.skip('TEST_POSTGRES_DSN is not set; use a disposable PostgreSQL database')
    path=tmp_path_factory.mktemp('policy')/'policy.yaml'
    path.write_text(json.dumps({MODEL:dict(hold=100000,markup_bps=1500,max_input_bytes=512,
                             max_output_tokens=120,token_field='max_tokens',allow_zero_cost=False)}))
    setup=path.with_name('setup.json')
    setup.write_text(json.dumps({'settings':{'domain':'ai.example.test','extra_tls_port':0,'daily':'3','monthly':'25','initial':'0','models':[],
              'registration':False,'smtp_host':'','smtp_port':587,'smtp_from':'','smtp_user':''},'configured':{}}))
    test_cfg=dict(CONTROL_SECRET='7'*64,CORTEXA_SETUP_VIEW=str(setup),DATABASE_URL=dsn,APP_DOMAIN='ai.example.test',PROXY_URL='http://lite.example.test',
                  LITELLM_MASTER_KEY='sk-test-only-master-key-00001',TOKEN_PEPPER='test-only-pepper',
                  FLASK_SECRET='this-is-a-test-only-flask-secret',WALLET_OIDC_SECRET='test-oidc-secret',
                  WALLET_POLICY=str(path))
    with pytest.MonkeyPatch.context() as mp:
        for k,v in test_cfg.items(): mp.setenv(k,v)
        mod=importlib.import_module('app')
        mod.app.config['TESTING']=True
        yield mod
        mod.ledger.pool.close()


def seed(mod, *, available=1000000, daily=None, monthly=None, budget=None):
    sid=str(uuid4())
    token=TOKEN+'-'+uuid4().hex
    row=mod.ledger.onboard(sid,'Sample user','test@example.test',available,daily,monthly)
    kid=mod.ledger.add_key(sid,mod.mac(token),mod.sha(token),'Fixture key',[MODEL],budget)
    key=mod.ledger.authenticate(mod.mac(token))
    assert key['id']==kid and row['id']==sid
    return sid,key,token


def request_headers(token,idem=None):
    h={'Authorization':'Bearer '+token}
    if idem: h['Idempotency-Key']=idem
    return h


def public(client,path,data,token,idem=None):
    return client.post(path,base_url='https://ai.example.test',json=data,headers=request_headers(token,idem))


def test_concurrent_single_wallet_and_idempotent_settlement(appmod):
    m=appmod
    sid,k,_=seed(m,available=100000)
    def reserve(i):
        try:
            return m.ledger.reserve(k,f'operation-{i}','digest',MODEL,100000,0)
        except Denied as err:
            assert err.status==402
            return None
    with ThreadPoolExecutor(max_workers=10) as pool:
        winners=[r for r in pool.map(reserve,range(12)) if r]
    assert len(winners)==1
    rid=winners[0]
    def settle(_):
        return m.ledger.finish(rid,sid,10000,10000,'success')
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert all(r['billed']==10000 for r in pool.map(settle,range(10)))
    data=m.dashboard(sid)
    assert data['account']['available']==90000 and data['account']['held']==0
    assert [e['action'] for e in data['events']]==['settle','reserve','initial']


@pytest.mark.parametrize('limit',['daily','monthly','budget'])
def test_limits_include_recent_holds(appmod,limit):
    m=appmod
    sid,key,_=seed(m,**{limit:150000})
    rid=m.ledger.reserve(key,'first','digest',MODEL,100000,0)
    with pytest.raises(Denied,match='limit'):
        m.ledger.reserve(key,'second','digest',MODEL,100000,0)
    m.ledger.finish(rid,sid,0,0,'rejected',refund=True)
    m.ledger.reserve(key,'second','digest',MODEL,100000,0)


def test_duplicate_conflict_and_admin_idempotency(appmod):
    m=appmod
    sid,key,_=seed(m)
    m.ledger.reserve(key,'same','digest',MODEL,100000,0)
    with pytest.raises(Denied,match='Duplicate'):
        m.ledger.reserve(key,'same','digest',MODEL,100000,0)
    with pytest.raises(Denied,match='different'):
        m.ledger.reserve(key,'same','digest2',MODEL,100000,0)
    assert m.ledger.adjust(ACTOR,sid,10,'adj-1','test')['available']==900010
    assert m.ledger.adjust(ACTOR,sid,10,'adj-1','test')['available']==900010
    with pytest.raises(Denied,match='different'):
        m.ledger.adjust(ACTOR,sid,11,'adj-1','test')


def test_gateway_refund_review_and_shared_balance(appmod,monkeypatch):
    m=appmod
    sid,k,token=seed(m,available=200000)
    hits=[]
    variants=[(200,'0.05'),(400,None),(200,None)]
    def mock(req):
        item=json.loads(req.content)
        assert req.headers['authorization']=='Bearer '+token
        assert item['stream'] is False
        assert item['metadata']['wallet_request_id']
        assert item['max_tokens']==120
        hits.append(item)
        code,cost=variants[len(hits)-1]
        h={'x-litellm-call-id':'fixture-call'}
        if cost is not None: h['x-litellm-response-cost']=cost
        return httpx.Response(code,headers=h,json={'id':'fixture','created':1,'choices':[
           {'message':{'content':'Test reply'},'finish_reason':'stop'}],
           'usage':{'prompt_tokens':2,'completion_tokens':1,'total_tokens':3}})
    monkeypatch.setattr(m,'gateway',httpx.Client(transport=httpx.MockTransport(mock)))
    with m.app.test_client() as c:
        stream=public(c,'/v1/chat/completions',dict(BODY,stream=True),token,'chat-1')
        assert stream.status_code==200 and b'data: [DONE]' in stream.data
        assert public(c,'/v1/chat/completions',dict(BODY,stream=True),token,'chat-1').status_code==409
        assert public(c,'/v1/chat/completions',BODY,token,'api-1').status_code==400
        assert public(c,'/v1/chat/completions',BODY,token,'api-2').status_code==502
        assert public(c,'/v1/chat/completions',BODY,token,'api-3').status_code==402
    d=m.dashboard(sid)
    assert d['account']['available']==42500 and d['account']['held']==100000
    assert {r['status'] for r in d['usage']}=={'review','refunded','settled'}
    assert len(hits)==3
    finished=next(row for row in d['usage'] if row['status']=='settled')
    assert (finished['input_tokens'],finished['output_tokens'])==(2,1)
    m.ledger.revoke(sid,k['id'])
    with m.app.test_client() as c:
        assert c.get('/v1/models',base_url='https://ai.example.test',headers=request_headers(token)).status_code==401


def test_above_hold_is_fail_closed(appmod,monkeypatch):
    m=appmod
    sid,_,token=seed(m)
    def mock(req): return httpx.Response(200,headers={'x-litellm-response-cost':'0.17'},json={})
    monkeypatch.setattr(m,'gateway',httpx.Client(transport=httpx.MockTransport(mock)))
    with m.app.test_client() as c:
        assert public(c,'/v1/chat/completions',BODY,token).status_code==502
    d=m.dashboard(sid)
    assert d['usage'][0]['status']=='review' and d['account']['held']==100000
    with pytest.raises(Denied,match='ten minutes'):
        m.ledger.finish(d['usage'][0]['id'],sid,0,None,'not verified',actor=ACTOR,refund=True)
    with m.ledger.pool.connection() as db:
        db.execute("UPDATE requests SET created_at=now()-interval '15 minutes' WHERE account_id=%s",(sid,))
    m.ledger.finish(d['usage'][0]['id'],sid,100000,None,'verified provider invoice',actor=ACTOR)
    assert m.dashboard(sid)['account']['held']==0


def test_portal_roles_origin_and_csrf(appmod):
    m=appmod
    sid,_,_=seed(m)
    base='https://ai.example.test'
    def session(admin):
        token=uuid4().hex+'x'*11
        with m.ledger.pool.connection() as db:
            db.execute("INSERT INTO web_sessions VALUES (%s,%s,%s,%s,now()+interval '10 minutes')",
                       (m.sha(token),sid,'fixture-csrf',admin))
        c=m.app.test_client()
        c.set_cookie(m.WEB,token,domain='ai.example.test',secure=True)
        return c
    with m.app.test_client() as c:
        assert c.get('/admin/',base_url=base).status_code==401
        assert c.get('/v1/models',base_url=base,headers=request_headers(m.MASTER)).status_code==401
    with session(False) as c:
        assert c.get('/account/',base_url=base).status_code==200
        assert c.get('/edge-auth',base_url=base).status_code==403
        assert c.get('/admin/',base_url=base).status_code==403
    with session(True) as c:
        assert c.get('/admin/',base_url=base).status_code==200
        assert c.get('/admin/users/'+sid+'/',base_url=base).status_code==200
        payload=dict(delta='0.01',idempotency_key='api-adjust',memo='fixture note')
        path='/admin/api/users/'+sid+'/adjust'
        assert c.post(path,base_url=base,json=payload).status_code==403
        headers={'Origin':base,'X-CSRF-Token':'fixture-csrf'}
        assert c.post(path,base_url=base,json=payload,headers=headers).status_code==200
        assert c.post(path,base_url=base,json=payload,headers=headers).status_code==200
    assert m.dashboard(sid)['account']['available']==1010000


def test_model_denial_and_revocation_on_disabled_account(appmod):
    m=appmod
    sid,k,token=seed(m)
    with pytest.raises(Denied,match='not permitted'):
        m.ledger.reserve(k,'wrong','digest','unknown',10000,0)
    m.ledger.configure(ACTOR,sid,True,None,None)
    with m.app.test_client() as c:
        assert c.get('/v1/models',base_url='https://ai.example.test',headers=request_headers(token)).status_code==401


def test_setup_admin_queue_encrypted_single_job(appmod):
    m=appmod
    sid,_,_=seed(m)
    base='https://ai.example.test'
    t='A'*43
    with m.ledger.pool.connection() as db:
        db.execute("INSERT INTO web_sessions VALUES (%s,%s,%s,%s,now()+interval '1 hour')",
                   (m.sha(t),sid,'test-csrf',True))
    data=dict(confirm='on',domain='example.test',extra_tls_port='8443',initial='1.00',daily='3.00',monthly='25',
              registration='',smtp_port='587',rows='0',OPENAI_API_KEY='fixture-key-not-real-0001')
    with m.app.test_client() as c:
        c.set_cookie(m.WEB,t,domain='ai.example.test',secure=True)
        assert c.get('/admin/setup/',base_url=base).status_code==200
        assert c.post('/admin/setup/',base_url=base,data=data).status_code==403
        h={'Origin':base,'X-CSRF-Token':'test-csrf'}
        assert c.post('/admin/setup/',base_url=base,data=data,headers=h).status_code==303
        assert c.post('/admin/setup/',base_url=base,data=data,headers=h).status_code==422
    from setup_portal import codec
    with m.ledger.pool.connection() as db:
        job=db.execute("SELECT * FROM setup_jobs WHERE status='queued'").fetchone()
        assert job['configuration']['extra_tls_port']==8443
        assert data['OPENAI_API_KEY'] not in job['encrypted_changes']
        assert json.loads(codec().decrypt(job['encrypted_changes'].encode()))['OPENAI_API_KEY']==data['OPENAI_API_KEY']
        db.execute("UPDATE setup_jobs SET status='applied',encrypted_changes=NULL WHERE id=%s",(job['id'],))
