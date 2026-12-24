"""Strict data validation shared by the UI and root reconciler. Standard library only."""
import re

DOMAIN=re.compile(r'(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?\Z')
ALIAS=re.compile(r'[a-z0-9][a-z0-9._-]{0,47}\Z')
PROVIDERS={'OPENAI_API_KEY':'openai','ANTHROPIC_API_KEY':'anthropic','GEMINI_API_KEY':'gemini'}
SECRETS=(*PROVIDERS,'SMTP_PASSWORD')
DOLLARS=re.compile(r'[0-9]{1,6}(?:\.[0-9]{1,6})?\Z')
MODEL=re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{1,120}\Z')
EMAIL=re.compile(r'[A-Za-z0-9.!%&*+/=?^_{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}\Z')


def need(b, msg):
    if not b:
        raise ValueError(msg)


def validate(cfg, keys):
    need(isinstance(cfg,dict) and isinstance(keys,dict),'Invalid setup document.')
    need(set(cfg)=={'domain','extra_tls_port','daily','monthly','initial','registration','smtp_host','smtp_port',
                   'smtp_from','smtp_user','models'},'Invalid setup fields.')
    need(isinstance(cfg['domain'],str) and DOMAIN.fullmatch(cfg['domain']),'Enter a valid public DNS hostname.')
    port=cfg['extra_tls_port']
    need(type(port) is int and (port==0 or 1024<=port<=65535),'Extra TLS port must be 1024 to 65535 or blank.')
    for name in ('daily','monthly','initial'):
        value=cfg[name]
        need(isinstance(value,str) and (DOLLARS.fullmatch(value) or (not value and name!='initial')),
             'Use a USD value with up to six decimals for credit and limits.')
    need(type(cfg['registration']) is bool,'Invalid registration flag.')
    for name in ('smtp_host','smtp_from','smtp_user'):
        value=cfg[name]
        need(isinstance(value,str) and len(value)<=200 and not any(ord(c)<33 or ord(c)>126 or c in "'\\" for c in value),
             'SMTP fields cannot contain spaces, single quotes or control characters.')
    need(type(cfg['smtp_port']) is int and 1<=cfg['smtp_port']<=65535,'Invalid SMTP port.')
    if cfg['registration']:
        need(DOMAIN.fullmatch(cfg['smtp_host']) and EMAIL.fullmatch(cfg['smtp_from']) and cfg['smtp_user'],
             'Public signup requires authenticated STARTTLS SMTP and a from address.')
    need(set(keys).issubset(SECRETS),'Invalid credential field.')
    for value in keys.values():
        need(isinstance(value,str) and len(value)<=1024 and all(32<ord(c)<127 and c not in "'\\" for c in value),
             'Keys cannot contain spaces, backslashes, single quotes or control characters.')
    rows=cfg['models']
    need(isinstance(rows,list) and len(rows)<=20,'Only 20 model aliases can be configured through setup.')
    aliases=set()
    for row in rows:
        need(isinstance(row,dict) and set(row)=={'alias','model','credential','enabled','hold_usd','markup_bps',
                                               'max_input_bytes','max_output_tokens','token_field','allow_zero_cost'},'Invalid model fields.')
        alias=row['alias']
        need(isinstance(alias,str) and ALIAS.fullmatch(alias) and alias not in aliases,'Enter unique, lowercase aliases.')
        aliases.add(alias)
        cred=row['credential']
        need(isinstance(cred,str) and cred in PROVIDERS,'Select a supported provider.')
        model=row['model']
        prefix=PROVIDERS[cred]+'/'
        need(isinstance(model,str) and model.startswith(prefix) and MODEL.fullmatch(model[len(prefix):]),
             'Enter only the provider model ID, not a URL or additional path.')
        hold=row['hold_usd']
        need(isinstance(hold,str) and DOLLARS.fullmatch(hold) and any(c in '123456789' for c in hold),'Hold must be above zero.')
        for name,lo,hi in (('markup_bps',0,100000),('max_input_bytes',512,120000),('max_output_tokens',1,16000)):
            need(type(row[name]) is int and lo<=row[name]<=hi,'Model limits or markup are outside their allowed bounds.')
        need(row['token_field'] in ('max_tokens','max_completion_tokens') and type(row['allow_zero_cost']) is bool
             and type(row['enabled']) is bool,'Invalid model option.')
    return cfg,keys



def validate_identity(entry, changes):
    from uuid import UUID
    need(isinstance(entry,dict) and isinstance(changes,dict),'Invalid identity action.')
    op=entry.get('identity_operation')
    if op=='create-temporary':
        need(set(entry)=={'identity_operation','username','email'} and set(changes)=={'USER_INITIAL_PASSWORD'},
             'Identity creation requires an email, username and a temporary password.')
        name=entry['username']; email=entry['email']; password=changes['USER_INITIAL_PASSWORD']
        need(isinstance(name,str) and re.fullmatch(r'[a-z][a-z0-9._-]{2,79}',name) and name!='platform-operator',
             'Enter a valid username of 3 to 80 characters.')
        need(isinstance(email,str) and len(email)<=200 and EMAIL.fullmatch(email),'Enter a verified email address.')
        need(isinstance(password,str) and 14<=len(password)<=128 and all(33<=ord(c)<=126 and c!='\\' for c in password)
             and bool(re.search(r'[A-Z]',password)) and bool(re.search(r'\d',password))
             and bool(re.search(r'[^a-zA-Z0-9]',password)),
             'Temporary password needs 14 characters, one capital, one digit and one symbol; no spaces or backslashes.')
    else:
        need(op in ('enable','disable','delete') and not changes and set(entry)=={'identity_operation','subject'},
             'Invalid identity lifecycle action.')
        need(str(UUID(entry['subject']))==entry['subject'],'Enter the exact identity UUID.')
    return entry,changes
