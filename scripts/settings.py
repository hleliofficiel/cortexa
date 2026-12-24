#!/usr/bin/env python3
"""Build configuration from .env and a single editable model catalog."""
import argparse
import json
import os
import re
import secrets
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DNS=re.compile(r'(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?\Z')
EMAIL=re.compile(r'^[A-Za-z0-9.!#$%&*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}$')
VAR=re.compile(r'[A-Z][A-Z_0-9]*\Z')
ALIAS=re.compile(r'[a-z0-9][a-z0-9._-]{0,47}\Z')
BACKEND=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{2,200}\Z')
PASSWORD_VARS=('PG_ROOT_PASSWORD','WALLET_DB_PASSWORD','LITELLM_DB_PASSWORD','KEYCLOAK_DB_PASSWORD',
 'MONGO_ROOT_PASSWORD','CHAT_DB_PASSWORD','KC_BOOTSTRAP_PASSWORD','PLATFORM_ADMIN_PASSWORD',
 'LITELLM_MASTER_KEY','LITELLM_SALT_KEY','LITELLM_UI_PASSWORD','TOKEN_PEPPER','FLASK_SECRET',
 'WALLET_OIDC_SECRET','LIBRECHAT_OIDC_SECRET','LIBRECHAT_OIDC_SESSION','CHAT_CREDS_KEY','CHAT_CREDS_IV',
 'CHAT_JWT_SECRET','CHAT_JWT_REFRESH','NATIVE_ADMIN_SECRET','CONTROL_SECRET')
CREDENTIALS=('OPENAI_API_KEY','ANTHROPIC_API_KEY','GEMINI_API_KEY')


def env_read(path):
    data={}
    for lineno,line in enumerate(path.read_text().splitlines(),1):
        line=line.strip()
        if not line or line.startswith('#'):
            continue
        key,sep,value=line.partition('=')
        if not sep or not VAR.fullmatch(key) or key in data:
            raise ValueError(f'{path.name}:{lineno}: expected a unique NAME=value')
        if len(value)>=2 and value.startswith("'") and value.endswith("'") and "'" not in value[1:-1]:
            value=value[1:-1]
        elif any(ch in value for ch in "'$\"`#\\ \t"):
            raise ValueError(f'{path.name}:{lineno}: use a single-quoted literal for special characters')
        if '\x00' in value:
            raise ValueError(f'{path.name}:{lineno}: invalid value')
        data[key]=value
    return data


def safe_write(path, body, mode):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(prefix='.render-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(temp,mode)
        os.replace(temp,path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def check_identity(domain,email,admin_email):
    if not DNS.fullmatch(domain) or not EMAIL.fullmatch(email) or not EMAIL.fullmatch(admin_email):
        raise ValueError('Use a lowercase public domain and valid operator email addresses')
    if any('$' in value or '`' in value or '#' in value for value in (email,admin_email)):
        raise ValueError('Use email addresses without shell or .env special characters')


def bootstrap(domain,email,admin_email):
    path=ROOT/'.env'
    check_identity(domain,email,admin_email)
    if path.exists():
        current=env_read(path)
        if (domain,email,admin_email)!=(current.get('APP_DOMAIN'),current.get('ACME_EMAIL'),current.get('ADMIN_EMAIL')):
            raise ValueError('Existing .env uses a different domain/email. The installer will not change them.')
        os.chmod(path,0o600)
        return
    data=env_read(ROOT/'.env.example')
    data.update(APP_DOMAIN=domain,ACME_EMAIL=email,ADMIN_EMAIL=admin_email)
    for var in PASSWORD_VARS:
        data[var]=secrets.token_hex(16 if var=='CHAT_CREDS_IV' else 32)
    data['LITELLM_MASTER_KEY']='sk-'+data['LITELLM_MASTER_KEY']
    data['PLATFORM_ADMIN_PASSWORD']='Ai9!'+data['PLATFORM_ADMIN_PASSWORD']
    safe_write(path,'\n'.join(f'{k}={v}' for k,v in data.items())+'\n',0o600)


def client(client_id,secret,redirects):
    ids={'wallet':'1b2c6806-1881-460d-8dce-23b7e2b5f1e0','librechat':'40d02c26-a1df-43b8-9fa3-1fcf70aa8570'}
    return {'id':ids[client_id],'clientId':client_id,'enabled':True,'protocol':'openid-connect','publicClient':False,
        'secret':secret,'standardFlowEnabled':True,'implicitFlowEnabled':False,
        'directAccessGrantsEnabled':False,'serviceAccountsEnabled':False,'redirectUris':redirects,
        'attributes':{'pkce.code.challenge.method':'S256','post.logout.redirect.uris':
                       redirects[0].split('/account/')[0]+'/account/' if client_id=='wallet' else
                       redirects[0].split('/oauth/')[0]+'/'},
        'protocolMappers':[{'name':'wallet realm roles','protocol':'openid-connect',
           'protocolMapper':'oidc-usermodel-realm-role-mapper','consentRequired':False,
           'config':{'multivalued':'true','user.attribute':'foo','id.token.claim':'true',
                     'access.token.claim':'false','userinfo.token.claim':'false',
                     'claim.name':'wallet_roles','jsonType.label':'String'}}]}


def realm(cfg):
    base='https://'+cfg['APP_DOMAIN']
    reg=cfg.get('PUBLIC_REGISTRATION','false')=='true'
    out={'realm':'ai','displayName':'Cortexa','enabled':True,'sslRequired':'external',
        'registrationAllowed':reg,'verifyEmail':True,'loginWithEmailAllowed':True,
        'duplicateEmailsAllowed':False,'editUsernameAllowed':False,
        'resetPasswordAllowed':reg,'rememberMe':False,'bruteForceProtected':True,
        'permanentLockout':False,'failureFactor':7,'maxFailureWaitSeconds':900,
        'accessTokenLifespan':300,'ssoSessionIdleTimeout':1800,'ssoSessionMaxLifespan':14400,
        'passwordPolicy':'length(14) and digits(1) and upperCase(1) and specialChars(1) and notUsername',
        'roles':{'realm':[{'name':'platform-admin','description':'Wallet and LibreChat operator'}]},
        'clients': [client('wallet',cfg['WALLET_OIDC_SECRET'],[base+'/account/callback']),
                    client('librechat',cfg['LIBRECHAT_OIDC_SECRET'],[base+'/oauth/openid/callback',
                                           base+'/api/admin/oauth/openid/callback'])],
        'users':[{'username':'platform-operator','email':cfg['ADMIN_EMAIL'],'emailVerified':True,
                'firstName':'Platform','lastName':'Operator','enabled':True,'realmRoles':['platform-admin'],
                'credentials':[{'type':'password','value':cfg['PLATFORM_ADMIN_PASSWORD'],'temporary':False}]}]}
    if reg:
        if not cfg.get('SMTP_HOST') or not EMAIL.fullmatch(cfg.get('SMTP_FROM','')):
            raise ValueError('SMTP_HOST and a valid SMTP_FROM are required for public registration')
        port=int(cfg.get('SMTP_PORT','587'))
        if not 1<=port<=65535 or cfg.get('SMTP_STARTTLS','true')!='true':
            raise ValueError('SMTP must use STARTTLS with a valid port')
        if not cfg.get('SMTP_USER') or not cfg.get('SMTP_PASSWORD'):
            raise ValueError('Configure authenticated SMTP credentials before enabling self-registration')
        out['smtpServer']={'host':cfg['SMTP_HOST'],'port':str(port),'from':cfg['SMTP_FROM'],
            'starttls':'true','ssl':'false','auth':'true','user':cfg['SMTP_USER'],'password':cfg['SMTP_PASSWORD']}
    return out


def bounded(value, name, low, high):
    if type(value) is not int or not low<=value<=high:
        raise ValueError(f'{name}: expected an integer in {low}..{high}')
    return value


def usd(value):
    if not isinstance(value,str) or not re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,6})?',value):
        raise ValueError('USD settings must be quoted nonnegative decimals with up to 6 decimals')
    return int(Decimal(value)*1_000_000)


def read_models():
    import yaml
    live=ROOT/'runtime'/'operator-models.json'
    return yaml.safe_load(live.read_text() if live.exists() else (ROOT/'config/models.yaml').read_text())


def configs(cfg):
    policy={}
    proxy={'model_list':[],'general_settings':{'master_key':'os.environ/LITELLM_MASTER_KEY',
           'database_url':'os.environ/DATABASE_URL','store_model_in_db':False,'disable_spend_logs':False,
           'disable_error_logs':True,'allow_requests_on_db_unavailable':False},
           'litellm_settings':{'drop_params':True,'set_verbose':False,'request_timeout':75,
                               'num_retries':0,'turn_off_message_logging':True},
           'router_settings':{'num_retries':0,'timeout':75}}
    source=read_models()
    if not isinstance(source,list) or len(source)>50:
        raise ValueError('config/models.yaml must contain at most 50 model entries')
    names=set()
    for row in source:
        if not isinstance(row,dict):
            raise ValueError('A model entry must be a YAML object')
        alias,model,cred=row['alias'],row['model'],row['credential']
        if not ALIAS.fullmatch(alias) or alias in names or not BACKEND.fullmatch(model) or cred not in CREDENTIALS:
            raise ValueError('Check model alias, unique name, provider model and credential name')
        names.add(alias)
        if type(row['enabled']) is not bool or type(row['allow_zero_cost']) is not bool:
            raise ValueError(f'{alias}: enabled and allow_zero_cost must be booleans')
        limit=usd(row['hold_usd'])
        if limit<=0:
            raise ValueError(f'{alias}: hold must be >0')
        item=dict(hold=limit, markup_bps=bounded(row['markup_bps'],'markup_bps',0,100000),
               max_input_bytes=bounded(row['max_input_bytes'],'max_input_bytes',512,120000),
               max_output_tokens=bounded(row['max_output_tokens'],'max_output_tokens',1,16000),
               token_field=row['token_field'],allow_zero_cost=row['allow_zero_cost'])
        if item['token_field'] not in ('max_tokens','max_completion_tokens'):
            raise ValueError(f'{alias}: invalid token_field')
        if not row['enabled'] or not cfg.get(cred):
            continue
        policy[alias]=item
        proxy['model_list'].append({'model_name':alias,'litellm_params':{'model':model,
                                    'api_key':f'os.environ/{cred}','num_retries':0}})
    lc={'version':'1.3.19','cache':True,'balance':{'enabled':False},
       'interface':{'fileSearch':False,'webSearch':False,
                    'agents':{'use':False,'create':False,'share':False,'public':False},'customWelcome':'Cortexa. Sign in, then open /account/ to create your Wallet Gateway key.'},
       'endpoints':{'allowedAddresses':['wallet:8080'],'custom':[]}}
    if policy:
        lc['endpoints']['custom'].append({'name':'Wallet Gateway','apiKey':'user_provided',
                'baseURL':'http://wallet:8080/v1','models':{'default':list(policy),'fetch':False},
                'titleConvo':False,'summarize':False,'modelDisplayLabel':'Wallet Gateway',
                'dropParams':['user','reasoning_effort']})
    return proxy,lc,policy


def render(check_only=False):
    cfg=env_read(ROOT/'.env')
    check_identity(cfg['APP_DOMAIN'],cfg['ACME_EMAIL'],cfg['ADMIN_EMAIL'])
    for var in PASSWORD_VARS:
        if len(cfg.get(var,''))<32:
            raise ValueError(f'{var}: generated secret is missing or too short')
    for var in ('PG_ROOT_PASSWORD','WALLET_DB_PASSWORD','LITELLM_DB_PASSWORD','KEYCLOAK_DB_PASSWORD',
                'MONGO_ROOT_PASSWORD','CHAT_DB_PASSWORD','CHAT_CREDS_KEY','CHAT_CREDS_IV'):
        if not re.fullmatch(r'[A-Za-z0-9]{32,128}',cfg[var]):
            raise ValueError(f'{var} must remain generated and URL-safe')
    for var in ('INITIAL_CREDIT_USD','DAILY_LIMIT_USD','MONTHLY_LIMIT_USD'):
        if cfg.get(var):
            usd(cfg[var])
    proxy,lc,policy=configs(cfg)
    identity=realm(cfg)
    if not check_only:
        runtime=ROOT/'runtime'
        runtime.mkdir(mode=0o700,exist_ok=True)
        os.chmod(runtime,0o700)
        (runtime/'realm').mkdir(mode=0o755,exist_ok=True)
        def js(path, obj):
            safe_write(runtime/path,json.dumps(obj,indent=2)+'\n',0o644)
        # JSON is also valid YAML. Values are encoded as data, not template code.
        js('litellm.yaml',proxy)
        js('librechat.yaml',lc)
        js('wallet-policy.yaml',policy)
        extra=int(cfg.get('EXTRA_TLS_PORT','0'))
        if extra!=0 and not 1024<=extra<=65535:
            raise ValueError('Invalid optional HTTPS entry port')
        js('ports.yml',{'services':{'edge':{'ports':[f'{extra}:443']}}} if extra else {})
        view={'domain':cfg['APP_DOMAIN'],'extra_tls_port':extra,'initial':cfg.get('INITIAL_CREDIT_USD') or '0',
             'daily':cfg.get('DAILY_LIMIT_USD',''),'monthly':cfg.get('MONTHLY_LIMIT_USD',''),
             'registration':cfg.get('PUBLIC_REGISTRATION')=='true','smtp_host':cfg.get('SMTP_HOST',''),
             'smtp_from':cfg.get('SMTP_FROM',''),'smtp_user':cfg.get('SMTP_USER',''),
             'smtp_port':int(cfg.get('SMTP_PORT') or 587),'models':read_models()}
        js('setup-view.json',{'settings':view,'configured':{k:bool(cfg.get(k)) for k in (*CREDENTIALS,'SMTP_PASSWORD')}})
        js('realm/ai-realm.json',identity)
        safe_write(runtime/'site.conf',(ROOT/'config/site.conf.in').read_text().replace('@DOMAIN@',cfg['APP_DOMAIN']),0o644)
    print('Enabled models: '+(', '.join(policy) if policy else '(none; add a provider key to .env)'))


def main():
    ap=argparse.ArgumentParser()
    subs=ap.add_subparsers(dest='mode',required=True)
    b=subs.add_parser('bootstrap'); b.add_argument('domain'); b.add_argument('email'); b.add_argument('admin_email')
    subs.add_parser('render'); subs.add_parser('check')
    g=subs.add_parser('get'); g.add_argument('variable',choices=['APP_DOMAIN','ACME_EMAIL','ADMIN_EMAIL'])
    args=ap.parse_args()
    try:
        if args.mode=='bootstrap': bootstrap(args.domain,args.email,args.admin_email)
        elif args.mode=='get': print(env_read(ROOT/'.env')[args.variable])
        else: render(args.mode=='check')
    except (KeyError,TypeError,ValueError,OSError) as exc:
        raise SystemExit(f'Configuration invalid: {exc}') from None

if __name__=='__main__': main()
