import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import yaml
from authlib.integrations.flask_client import OAuth
from flask import Flask, Response, abort, g, jsonify, redirect, render_template, request, session
from werkzeug.middleware.proxy_fix import ProxyFix
from psycopg.errors import UniqueViolation
from setup_portal import active_setup, enqueue, form_config
from setup_values import PROVIDERS, validate_identity

from ledger import CAP, Denied, Ledger
from meter import DEFINITE_REJECTION, IDEM, SCALE, amount, as_sse, bill, payload, safe_completion

app=Flask(__name__,static_url_path='/account/assets')
app.config.update(SECRET_KEY=os.environ['FLASK_SECRET'],MAX_CONTENT_LENGTH=512*1024,
                  SESSION_COOKIE_NAME='__Host-oidc_flow',SESSION_COOKIE_SECURE=True,
                  SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax',
                  PERMANENT_SESSION_LIFETIME=timedelta(minutes=10),
                  TRUSTED_HOSTS=[os.environ['APP_DOMAIN'],'wallet','localhost','127.0.0.1'],
                  MAX_FORM_MEMORY_SIZE=64*1024)
app.wsgi_app=ProxyFix(app.wsgi_app,x_proto=1)
PUBLIC='https://'+os.environ['APP_DOMAIN']
ISSUER=PUBLIC+'/auth/realms/ai'
PROXY=os.environ['PROXY_URL'].rstrip('/')
MASTER=os.environ['LITELLM_MASTER_KEY']
PEPPER=os.environ['TOKEN_PEPPER'].encode()
WEB='__Host-wallet'
INITIAL=amount(os.environ.get('INITIAL_CREDIT_USD','0'))
DAY=amount(os.environ.get('DAILY_LIMIT_USD',''),True)
MONTH=amount(os.environ.get('MONTHLY_LIMIT_USD',''),True)
POLICY=yaml.safe_load(Path(os.environ['WALLET_POLICY']).read_text())
log=logging.getLogger('gunicorn.error')
ledger=Ledger(os.environ['DATABASE_URL'])
ledger.start()
gateway=httpx.Client(timeout=httpx.Timeout(100,connect=4,pool=5),trust_env=False,
                     limits=httpx.Limits(max_connections=24,max_keepalive_connections=8))
auth=OAuth(app)
auth.register('oidc',client_id='wallet',client_secret=os.environ['WALLET_OIDC_SECRET'],
              server_metadata_url=ISSUER+'/.well-known/openid-configuration',
              client_kwargs={'scope':'openid profile email','code_challenge_method':'S256','timeout':10})


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def mac(value):
    return hmac.new(PEPPER,value.encode(),hashlib.sha256).hexdigest()


def authz(token):
    return {'Authorization':'Bearer '+token}


def bearer():
    val=request.headers.get('Authorization','')
    if not re.fullmatch(r'Bearer [A-Za-z0-9._-]{16,256}',val,re.I):
        raise Denied(401,'A valid Bearer API key is required')
    token=val[7:]
    return token,ledger.authenticate(mac(token))


def portal(need_admin=False,mutation=False):
    token=request.cookies.get(WEB,'')
    if re.fullmatch(r'[A-Za-z0-9_-]{43}',token):
        with ledger.pool.connection() as db:
            g.user=db.execute('''SELECT a.*,s.csrf,s.is_admin FROM web_sessions s JOIN accounts a
                ON a.id=s.account_id WHERE s.digest=%s AND s.expires_at>now() AND NOT a.disabled''',
                (sha(token),)).fetchone()
    if not g.get('user'):
        raise Denied(401,'Sign in to your wallet account')
    if need_admin and not g.user['is_admin']:
        raise Denied(403,'Admin access required')
    if mutation:
        csrf=request.headers.get('X-CSRF-Token') or request.form.get('csrf','')
        if request.headers.get('Origin')!=PUBLIC or not hmac.compare_digest(csrf,g.user['csrf']):
            raise Denied(403,'Invalid request origin or CSRF token')
    return g.user


@app.errorhandler(Denied)
def denied(exc):
    if request.path.startswith(('/v1/','/account/api/','/admin/api/')):
        return jsonify(error={'message':exc.message,'type':'wallet_error','code':exc.status}),exc.status
    if request.path=='/edge-auth':
        return '',exc.status
    return render_template('message.html',title='Request unavailable',message=exc.message),exc.status


@app.errorhandler(ValueError)
def invalid_input(exc):
    return denied(Denied(422,'Invalid value. Use a UUID where required and a USD decimal with at most six decimal places.'))


@app.after_request
def headers(res):
    res.headers['Cache-Control']='no-store'
    res.headers['X-Content-Type-Options']='nosniff'
    if not request.path.startswith('/v1/'):
        res.headers['Referrer-Policy']='no-referrer'
        res.headers['Content-Security-Policy']="default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    return res


@app.get('/ready')
def ready():
    with ledger.pool.connection() as db:
        db.execute('SELECT 1')
    return {'ready':True}


@app.get('/edge-auth')
def edge_auth():
    portal(need_admin=True)
    return '',204


@app.get('/account/login')
def login():
    session.clear()
    session.permanent=True
    target=request.args.get('next','')
    session['target']='/admin/' if target=='admin' else '/account/'
    return auth.oidc.authorize_redirect(PUBLIC+'/account/callback')


@app.get('/account/callback')
def callback():
    target=session.get('target','/account/')
    try:
        claims=auth.oidc.authorize_access_token()['userinfo']
        sid=str(UUID(claims['sub']))
        if not claims.get('email') or claims.get('email_verified') is not True:
            raise Denied(403,'Verify your email with the sign-in service first')
        account=ledger.onboard(sid,str(claims.get('preferred_username',''))[:120],
                               str(claims['email'])[:254],INITIAL,DAY,MONTH)
        if account['disabled']:
            raise Denied(403,'Account disabled')
    except Denied:
        raise
    except Exception as exc:
        log.warning('oidc_callback_failed type=%s',type(exc).__name__)
        raise Denied(400,'Sign-in failed. Restart sign-in from the account page.') from None
    finally:
        session.clear()
    role=claims.get('wallet_roles',[])
    admin=isinstance(role,list) and 'platform-admin' in role
    ttl=1800 if admin else 14400
    token=secrets.token_urlsafe(32)
    with ledger.pool.connection() as db:
        db.execute('DELETE FROM web_sessions WHERE expires_at<=now()')
        db.execute('INSERT INTO web_sessions VALUES (%s,%s,%s,%s,now()+make_interval(secs => %s))',
                   (sha(token),sid,secrets.token_urlsafe(32),admin,ttl))
    res=redirect(target,303)
    res.set_cookie(WEB,token,max_age=ttl,secure=True,httponly=True,samesite='Lax')
    return res


@app.post('/account/logout')
def logout():
    portal(mutation=True)
    with ledger.pool.connection() as db:
        db.execute('DELETE FROM web_sessions WHERE digest=%s',(sha(request.cookies[WEB]),))
    res=redirect(ISSUER+'/protocol/openid-connect/logout?client_id=wallet&post_logout_redirect_uri='+PUBLIC+'/account/',303)
    res.delete_cookie(WEB,secure=True,httponly=True,samesite='Lax')
    return res


@app.template_filter('usd')
def usd(n):
    if n is None:
        return 'Unlimited'
    n=int(n)
    return f'{"-" if n<0 else ""}${abs(n)//SCALE:,}.{abs(n)%SCALE:06d}'


def dashboard(sid):
    with ledger.pool.connection() as db:
        user=db.execute('SELECT * FROM accounts WHERE id=%s',(sid,)).fetchone()
        if not user:
            raise Denied(404,'Account not found')
        keys=db.execute('''SELECT k.id,k.label,k.created_at,k.revoked_at,k.allowed_models,k.budget,
            COALESCE((SELECT SUM(r.billed) FROM requests r WHERE r.key_id=k.id),0)::bigint AS spent
            FROM api_keys k WHERE k.account_id=%s ORDER BY k.created_at DESC LIMIT 100''',(sid,)).fetchall()
        usage=db.execute('''SELECT id,key_id,model,status,billed,hold,provider_cost,proxy_call_id,reason,created_at,input_tokens,output_tokens
                     FROM requests WHERE account_id=%s ORDER BY created_at DESC LIMIT 100''',(sid,)).fetchall()
        events=db.execute('''SELECT id,action,delta_available,delta_held,available_after,held_after,memo,created_at
                     FROM ledger WHERE account_id=%s ORDER BY id DESC LIMIT 100''',(sid,)).fetchall()
    return dict(account=user,keys=keys,usage=usage,events=events)


@app.get('/account/')
def account_page():
    user=portal()
    return render_template('account.html',**dashboard(user['id']),policies=POLICY)


@app.get('/account/api/wallet')
def account_api():
    user=portal()
    return jsonify(dashboard(user['id']),csrf=user['csrf'])


def input_data():
    if request.is_json:
        body=request.get_json()
        if not isinstance(body,dict):
            raise Denied(400,'Expected a JSON object')
        return body
    return request.form


def create_key(sid,data):
    label=str(data.get('label','')).strip()
    if not 1<=len(label)<=48:
        raise Denied(422,'Key label must contain 1 to 48 characters')
    models=data.getlist('models') if hasattr(data,'getlist') else data.get('models')
    if not isinstance(models,list) or not models or len(models)>len(POLICY) or any(not isinstance(x,str) or x not in POLICY for x in models):
        raise Denied(422,'Select at least one enabled model')
    models=sorted(set(models))
    budget=amount(data.get('budget'),True)
    if budget is not None and budget<0:
        raise Denied(422,'Key budget must be positive or left blank')
    with ledger.pool.connection() as db:
        active=db.execute('SELECT count(*) AS n FROM api_keys WHERE account_id=%s AND revoked_at IS NULL',(sid,)).fetchone()['n']
        if active>=12:
            raise Denied(409,'Revoke a key before creating another (max 12)')
    try:
        res=gateway.post(PROXY+'/key/generate',headers=authz(MASTER),json={
            'models':models,'key_alias':'wallet-'+uuid4().hex,'metadata':{'wallet_subject':sid}})
        res.raise_for_status()
        token=res.json()['key']
        if not isinstance(token,str) or not re.fullmatch(r'sk-[A-Za-z0-9._-]{16,250}',token) or token==MASTER:
            raise ValueError('Bad provider key')
    except Exception as exc:
        log.warning('virtual_key_create_failed type=%s',type(exc).__name__)
        raise Denied(502,'LiteLLM could not issue a key') from None
    try:
        key_id=ledger.add_key(sid,mac(token),sha(token),label,models,budget)
    except Exception:
        delete_proxy_key(token)
        raise
    return key_id,token


def delete_proxy_key(value):
    try:
        res=gateway.post(PROXY+'/key/delete',headers=authz(MASTER),json={'keys':[value]})
        return res.is_success
    except httpx.HTTPError:
        return False


@app.post('/account/key')
@app.post('/account/api/keys')
def key_create():
    user=portal(mutation=True)
    key_id,token=create_key(user['id'],input_data())
    if request.is_json:
        return jsonify(key_id=key_id,api_key=token),201
    return render_template('secret.html',token=token),201


@app.post('/account/key/<uuid:key_id>/revoke')
@app.post('/account/api/keys/<uuid:key_id>/revoke')
@app.post('/admin/key/<uuid:key_id>/revoke')
@app.post('/admin/api/keys/<uuid:key_id>/revoke')
def key_revoke(key_id):
    admin=request.path.startswith('/admin/')
    user=portal(need_admin=admin,mutation=True)
    digest=ledger.revoke(user['id'],key_id,admin)
    upstream=delete_proxy_key(digest)
    if not upstream:
        log.warning('virtual_key_delete_not_confirmed key_id=%s',key_id)
    if request.path.startswith(('/account/api','/admin/api')):
        return {'revoked_in_wallet':True,'upstream_delete_http_success':upstream}
    return render_template('message.html',title='Key revoked',message=(
      'This key cannot enter the wallet gateway. Requests already in flight may finish. '
      + ('LiteLLM accepted the deletion request.' if upstream else 'LiteLLM deletion was not confirmed.')))


@app.route('/admin/setup/',methods=['GET','POST'])
def setup_page():
    admin=portal(need_admin=True,mutation=request.method=='POST')
    view=active_setup()
    error=None
    if request.method=='POST':
        try:
            if request.form.get('confirm')!='on':
                raise ValueError('Confirm the restart before applying setup.')
            configuration,changes=form_config(request.form)
            with ledger.pool.connection() as db:
                ident=enqueue(db,admin['id'],configuration,changes)
                ledger.audit(db,admin['id'],'setup.queue',ident,configuration['domain'])
            return redirect('/admin/setup/',303)
        except ValueError as exc:
            error=str(exc)[:220]
        except UniqueViolation:
            error='A configuration change is already queued.'
    with ledger.pool.connection() as db:
        job=db.execute("""SELECT id,configuration->>'domain' AS domain,status,note
                          FROM setup_jobs WHERE NOT (configuration ? 'identity_operation') ORDER BY id DESC LIMIT 1""").fetchone()
    rows=list(view['settings']['models'])
    if len(rows)<20:
        rows.append(dict(alias='',model='',credential='OPENAI_API_KEY',enabled=True,hold_usd='0.10',markup_bps=1500,
                         max_input_bytes=24000,max_output_tokens=1200,token_field='max_tokens',allow_zero_cost=False))
    return render_template('setup.html',settings=view['settings'],configured=view['configured'],rows=rows,
                           providers=PROVIDERS,job=job,error=error), (422 if error else 200)


@app.post('/admin/identities/queue')
def identity_queue():
    admin=portal(need_admin=True,mutation=True)
    if request.form.get('confirm')!='on':
        raise Denied(422,'Confirm the identity change before continuing')
    op=request.form.get('action','')
    if op=='create-temporary':
        entry=dict(identity_operation=op,username=request.form.get('username','').strip(),
                   email=request.form.get('email','').strip())
        changes={'USER_INITIAL_PASSWORD':request.form.get('temporary','')}
    else:
        entry=dict(identity_operation=op,subject=request.form.get('subject',''))
        changes={}
        if entry['subject']==admin['id']:
            raise Denied(422,'You cannot perform this action on your own identity')
    try:
        validate_identity(entry,changes)
        with ledger.pool.connection() as db:
            ident=enqueue(db,admin['id'],entry,changes)
            ledger.audit(db,admin['id'],'identity.queue',ident,op)
    except ValueError as exc:
        raise Denied(422,str(exc)) from None
    except UniqueViolation:
        raise Denied(409,'Wait for the previous configuration or identity action') from None
    return redirect('/admin/',303)


@app.get('/admin/')
@app.get('/admin/api/overview')
def admin_index():
    portal(need_admin=True)
    q=request.args.get('q','')[:80]
    with ledger.pool.connection() as db:
        identity_jobs=db.execute("SELECT id,status,note,configuration->>'identity_operation' AS action FROM setup_jobs WHERE configuration ? 'identity_operation' ORDER BY id DESC LIMIT 8").fetchall()
        ac=db.execute('''SELECT id,username,email,available,held,disabled,created_at FROM accounts
                   WHERE strpos(lower(username||email||id),lower(%s))>0 OR %s=''
                   ORDER BY created_at DESC LIMIT 100''',(q,q)).fetchall()
        rows=db.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 50').fetchall()
        holds=db.execute('''SELECT id,account_id,model,status,reason,hold,created_at,proxy_call_id
            FROM requests WHERE status IN ('reserved','review') ORDER BY created_at LIMIT 100''').fetchall()
        total=db.execute('''SELECT count(*) AS requests,COALESCE(SUM(billed),0)::text AS billed,
            COALESCE(SUM(provider_cost),0)::text AS provider_cost FROM requests''').fetchone()
    data=dict(accounts=ac,audit=rows,holds=holds,totals=total,policies=POLICY,identity_jobs=identity_jobs,csrf=g.user['csrf'])
    if request.path.startswith('/admin/api/'):
        return jsonify(data)
    return render_template('admin.html',**data,q=q)


@app.get('/admin/users/<uuid:sid>/')
@app.get('/admin/api/users/<uuid:sid>')
def admin_user(sid):
    portal(need_admin=True)
    data=dashboard(str(sid))
    if request.path.startswith('/admin/api'):
        return jsonify(data)
    return render_template('admin_user.html',**data,policies=POLICY,idem=uuid4().hex)


@app.post('/admin/users/<uuid:sid>/adjust')
@app.post('/admin/api/users/<uuid:sid>/adjust')
def admin_adjust(sid):
    operator=portal(need_admin=True,mutation=True)
    d=input_data()
    delta=amount(d.get('delta'))
    idem=d.get('idempotency_key','')
    memo=str(d.get('memo','')).strip()
    if not delta or not isinstance(idem,str) or not IDEM.fullmatch(idem) or not 1<=len(memo)<=240:
        raise Denied(422,'A nonzero amount, an adjustment ID and a short reason are required')
    row=ledger.adjust(operator['id'],str(sid),delta,idem,memo)
    return jsonify(row) if request.is_json else redirect('/admin/users/'+str(sid)+'/',303)


@app.post('/admin/users/<uuid:sid>/configure')
@app.post('/admin/api/users/<uuid:sid>/configure')
def admin_config(sid):
    operator=portal(need_admin=True,mutation=True)
    d=input_data()
    disabled=d.get('disabled')
    if type(disabled) not in (bool,str) or disabled not in (True,False,'true','false'):
        raise Denied(422,'Specify disabled=true or disabled=false')
    daily,monthly=amount(d.get('daily'),True),amount(d.get('monthly'),True)
    if any(x is not None and x<0 for x in (daily,monthly)):
        raise Denied(422,'Limits must be nonnegative or left blank')
    ledger.configure(operator['id'],str(sid),disabled in (True,'true'),daily,monthly)
    return jsonify(updated=True) if request.is_json else redirect('/admin/users/'+str(sid)+'/',303)


@app.post('/admin/users/<uuid:sid>/requests/<uuid:rid>/resolve')
@app.post('/admin/api/users/<uuid:sid>/requests/<uuid:rid>/resolve')
def admin_resolve(sid,rid):
    operator=portal(need_admin=True,mutation=True)
    d=input_data()
    action=d.get('action')
    memo=str(d.get('memo','')).strip()
    if action not in ('refund','settle') or not 1<=len(memo)<=240:
        raise Denied(422,'Select a resolution and provide the evidence or rationale')
    billed=0 if action=='refund' else amount(d.get('charge'))
    out=ledger.finish(rid,str(sid),billed,None,memo,actor=operator['id'],refund=action=='refund')
    return jsonify(out) if request.is_json else redirect('/admin/users/'+str(sid)+'/',303)


@app.get('/v1/models')
def openai_models():
    _,key=bearer()
    return {'object':'list','data':[dict(id=m,object='model',created=0,owned_by='wallet')
                                    for m in sorted(set(key['allowed_models']).intersection(POLICY))]}


@app.post('/v1/chat/completions')
def completion():
    secret,key=bearer()
    body,stream,usage,policy=payload(request.get_json(),POLICY)
    idem=request.headers.get('Idempotency-Key',uuid4().hex)
    if not IDEM.fullmatch(idem):
        raise Denied(400,'Invalid Idempotency-Key')
    fingerprint=mac(json.dumps([body,stream,usage],sort_keys=True,ensure_ascii=True,separators=(',',':')))
    model=body['model']
    sid=key['account_id']
    rid=ledger.reserve(key,idem,fingerprint,model,policy['hold'],policy['markup_bps'])
    body['metadata']={'wallet_request_id':str(rid)}
    call_id=None
    deadline=time.monotonic()+120
    try:
        with gateway.stream('POST',PROXY+'/v1/chat/completions',headers=authz(secret),json=body) as r:
            call_id=r.headers.get('x-litellm-call-id','')[:120] or None
            if r.status_code in DEFINITE_REJECTION and r.headers.get('x-litellm-response-cost') in (None,'0','0.0'):
                ledger.finish(rid,sid,0,0,'upstream_rejected_'+str(r.status_code),refund=True,call_id=call_id)
                return jsonify(error={'message':'Upstream rejected this request. Hold released.','request_id':str(rid)}),r.status_code
            if r.status_code!=200:
                raise ValueError('Unexpected status')
            actual,charge=bill(r.headers.get('x-litellm-response-cost'),policy['markup_bps'])
            if actual==0 and not policy['allow_zero_cost']:
                raise ValueError('Zero cost not enabled')
            if charge>policy['hold']:
                ledger.review(rid,sid,'cost_exceeded_hold',call_id,actual)
                return jsonify(error={'message':'Request is held for billing review.','request_id':str(rid)}),502
            chunks=bytearray()
            for chunk in r.iter_bytes():
                if time.monotonic()>deadline:
                    raise ValueError('Upstream exceeded wall-clock deadline')
                chunks.extend(chunk)
                if len(chunks)>1024*1024:
                    raise ValueError('Response exceeded size limit')
            value=safe_completion(json.loads(chunks),model)
        ledger.finish(rid,sid,charge,actual,'completed',call_id=call_id,usage=value.get('usage'))
    except (httpx.HTTPError,ValueError) as exc:
        ledger.review(rid,sid,'upstream_outcome_unknown',call_id)
        log.warning('completion_review request_id=%s error_type=%s',rid,type(exc).__name__)
        return jsonify(error={'message':'Request is held for billing review.','request_id':str(rid)}),502
    if stream:
        res=Response(as_sse(value,usage),mimetype='text/event-stream')
        res.headers['X-Accel-Buffering']='no'
    else:
        res=jsonify(value)
    res.headers['X-Request-ID']=str(rid)
    return res
