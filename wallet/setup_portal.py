import base64
import json
import os
from pathlib import Path
from cryptography.fernet import Fernet
from psycopg.types.json import Jsonb
from setup_values import PROVIDERS, SECRETS, validate


def codec():
    return Fernet(base64.urlsafe_b64encode(bytes.fromhex(os.environ['CONTROL_SECRET'])))


def active_setup():
    return json.loads(Path(os.environ['CORTEXA_SETUP_VIEW']).read_text())


def form_config(form):
    config={'domain':form.get('domain','').strip().lower(),
            'extra_tls_port':int(form.get('extra_tls_port') or 0),
            'initial':form.get('initial','0').strip(),'daily':form.get('daily','').strip(),
            'monthly':form.get('monthly','').strip(),'registration':form.get('registration')=='on',
            'smtp_host':form.get('smtp_host','').strip(),'smtp_from':form.get('smtp_from','').strip(),
            'smtp_user':form.get('smtp_user','').strip(),'smtp_port':int(form.get('smtp_port') or 587),
            'models':[]}
    changes={}
    for name in SECRETS:
        value=form.get(name,'')
        if value:
            changes[name]=value
        elif form.get('clear_'+name)=='on':
            changes[name]=''
    count=int(form.get('rows','0'))
    if not 0<=count<=20:
        raise ValueError('Too many model rows.')
    for i in range(count):
        def val(key,default=''):
            return form.get(f'm{i}_{key}',default).strip()
        alias=val('alias')
        if not alias:
            continue
        provider=val('credential')
        if provider not in PROVIDERS:
            raise ValueError('Select a supported provider.')
        params={'alias':alias,'credential':provider,'model':PROVIDERS[provider]+'/'+val('model'),
                'enabled':val('enabled')=='on','hold_usd':val('hold_usd'),
                'markup_bps':int(val('markup_bps','1500')),'max_input_bytes':int(val('max_input_bytes','24000')),
                'max_output_tokens':int(val('max_output_tokens','1200')),
                'token_field':val('token_field','max_tokens'),'allow_zero_cost':val('allow_zero_cost')=='on'}
        config['models'].append(params)
    return validate(config,changes)


def enqueue(db, actor, cfg, changes):
    data=codec().encrypt(json.dumps(changes).encode()).decode() if changes else None
    return db.execute('''INSERT INTO setup_jobs(actor,configuration,encrypted_changes) VALUES (%s,%s,%s)
                   RETURNING id''',(actor,Jsonb(cfg),data)).fetchone()['id']
