#!/usr/bin/env python3
"""Root-owned local bridge. Accepts only strictly typed Cortexa setup settings."""
import fcntl
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

from settings import ROOT, env_read, safe_write, realm, usd
sys.path.insert(0,str(ROOT/'wallet'))
from setup_values import validate, validate_identity

DC=str(ROOT/'scripts/dc')
IDP=str(ROOT/'scripts/idp.sh')
ENV=ROOT/'.env'
MODELS=ROOT/'runtime/operator-models.json'


def cmd(*args,timeout=180,capture=False,stdin=None):
    return subprocess.run(list(args),cwd=ROOT,check=True,text=True,timeout=timeout,
                          stdout=subprocess.PIPE if capture else None,input=stdin).stdout


def wallet(*params,capture=False):
    return cmd(DC,'exec','-T','wallet','python','/app/setup_cli.py',*params,capture=capture,timeout=40)


def checkpoint():
    return env_read(ENV), ENV.read_text(), MODELS.read_text() if MODELS.exists() else None


def dotenv(cfg):
    def literal(v):
        if any(c in v for c in "'\\\r\n\0"):
            raise ValueError('Unsupported environment literal')
        return "'"+v+"'"
    return ''.join(f'{k}={literal(v)}\n' for k,v in cfg.items())


def combined(old,wanted,changes):
    model_cfg,changes=validate(wanted,changes)
    new=dict(old)
    new.update(changes)
    new.update(APP_DOMAIN=model_cfg['domain'], EXTRA_TLS_PORT=str(model_cfg['extra_tls_port']),
     INITIAL_CREDIT_USD=model_cfg['initial'],DAILY_LIMIT_USD=model_cfg['daily'],MONTHLY_LIMIT_USD=model_cfg['monthly'],
     PUBLIC_REGISTRATION='true' if model_cfg['registration'] else 'false',SMTP_HOST=model_cfg['smtp_host'],
     SMTP_PORT=str(model_cfg['smtp_port']),SMTP_FROM=model_cfg['smtp_from'],SMTP_USER=model_cfg['smtp_user'],SMTP_STARTTLS='true')
    realm(new) # Checks SMTP credentials and correct HTTPS callbacks before changing host state.
    for var in ('INITIAL_CREDIT_USD','DAILY_LIMIT_USD','MONTHLY_LIMIT_USD'):
        if new[var]: usd(new[var])
    return new, model_cfg['models']


def render():
    cmd(sys.executable,str(ROOT/'scripts/settings.py'),'render',timeout=45)
    cmd(DC,'config','--quiet',timeout=50)


def restart(identity=False):
    if identity:
        cmd(DC,'up','-d','--force-recreate','--wait','--wait-timeout','420','identity',timeout=460)
    cmd(DC,'up','-d','--force-recreate','--wait','--wait-timeout','540',
        'edge','wallet','litellm','chat','native-admin',timeout=580)


def check_port(new,old):
    if not new or new==old:
        return
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
        sock.bind(('0.0.0.0',new))


def identity_job(job):
    ident=str(int(job['id']))
    try:
        entry,changes=validate_identity(job['configuration'],job['changes'])
        action=entry['identity_operation']
        if action=='create-temporary':
            cmd(IDP,action,entry['username'],entry['email'],stdin=changes['USER_INITIAL_PASSWORD']+'\n',capture=True,timeout=120)
        else:
            cmd(IDP,action,entry['subject'],capture=True,timeout=120)
        wallet('applied',ident,'Identity operation completed. The Wallet profile is created on first wallet sign-in.')
    except Exception:
        wallet('failed',ident,'Identity operation could not be fully confirmed. Check local identity state before retrying.')


def process(job):
    if 'identity_operation' in job['configuration']:
        identity_job(job)
        return
    job_id=str(int(job['id']))
    old,text,models=checkpoint()
    phase='Validate input and available ports'
    saved=False
    domain_change=False
    registration_change=False
    try:
        new,model_rows=combined(old,job['configuration'],job['changes'])
        domain=new['APP_DOMAIN']
        check_port(int(new.get('EXTRA_TLS_PORT','0')),int(old.get('EXTRA_TLS_PORT','0')))
        domain_change=domain!=old['APP_DOMAIN']
        registration_change=any(new.get(k)!=old.get(k) for k in ('PUBLIC_REGISTRATION','SMTP_HOST',
                    'SMTP_PORT','SMTP_FROM','SMTP_USER','SMTP_PASSWORD'))
        if domain_change:
            phase='Verify DNS and obtain new domain certificate'
            socket.getaddrinfo(domain,80,proto=socket.IPPROTO_TCP)
            cmd('/usr/bin/certbot','certonly','--webroot','-w','/var/lib/ai-platform-acme','--cert-name',domain,
                '-d',domain,'--non-interactive','--agree-tos','--email',new['ACME_EMAIL'],'--keep-until-expiring',timeout=160)
            if not (Path('/etc/letsencrypt/live')/domain/'fullchain.pem').is_file():
                raise RuntimeError('Certificate missing')
        phase='Render validated configuration'
        saved=True
        safe_write(ENV,dotenv(new),0o600)
        safe_write(MODELS,json.dumps(model_rows,indent=2)+'\n',0o600)
        render()
        if domain_change:
            phase='Update Keycloak callback allowlists'
            cmd(IDP,'sync-clients',domain,timeout=120)
        if registration_change:
            phase='Apply registration policy'
            cmd(IDP,'sync-registration',timeout=120)
        phase='Restart affected services and wait for health checks'
        restart(domain_change)
        if domain_change:
            phase='Check public TLS and updated identity issuer'
            cmd('/usr/bin/curl','--silent','--show-error','--fail','--max-time','15',
                'https://'+domain+'/auth/realms/ai/.well-known/openid-configuration',capture=True,timeout=20)
        wallet('applied',job_id,'Server configuration applied and container health checks passed.')
    except Exception:
        print('Cortexa setup '+job_id+' failed during: '+phase,file=sys.stderr)
        if saved:
            try:
                safe_write(ENV,text,0o600)
                if models is None: MODELS.unlink(missing_ok=True)
                else: safe_write(MODELS,models,0o600)
                render()
                if domain_change:
                    cmd(DC,'up','-d','--wait','--wait-timeout','420','identity',timeout=460)
                    cmd(IDP,'sync-clients',old['APP_DOMAIN'],timeout=120)
                if registration_change:
                    cmd(IDP,'sync-registration',timeout=120)
                restart(False)
            except Exception:
                print('Cortexa could not confirm automatic rollback. Inspect the local service and repair before reopening.',file=sys.stderr)
                wallet('failed',job_id,'Apply and automatic rollback could not be confirmed. Inspect host service logs.')
                return
        wallet('failed',job_id,'Not applied. Failed during: '+phase+'. Check host logs and correct the settings.')


def main():
    if os.geteuid()!=0:
        raise SystemExit('Host reconciliation is a local root-only action.')
    os.umask(0o077)
    with open('/run/lock/ai-platform-install.lock','a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return
        raw=wallet('next',capture=True)
        job=json.loads(raw)
        if job:
            process(job)

if __name__=='__main__': main()
