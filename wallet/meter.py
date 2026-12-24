import json
import re
from decimal import Decimal, InvalidOperation, ROUND_CEILING, localcontext
from ledger import CAP, Denied

SCALE=1_000_000
ALIAS=re.compile(r'^[a-z0-9][a-z0-9._-]{0,47}$')
IDEM=re.compile(r'^[a-zA-Z0-9_.:-]{1,120}$')
DEFINITE_REJECTION={400,401,403,404,413,422}


def amount(value, allow_blank=False):
    if value in ('',None) and allow_blank:
        return None
    if isinstance(value,bool) or not isinstance(value,(str,int,Decimal)):
        raise ValueError('Use a decimal string in USD')
    raw=str(value)
    if not re.fullmatch(r'-?[0-9]{1,10}(?:\.[0-9]{1,6})?',raw):
        raise ValueError('USD must have at most six decimals')
    number=int(Decimal(raw)*SCALE)
    if abs(number)>CAP:
        raise ValueError('Amount out of range')
    return number


def bill(header, bps):
    if not header or len(header)>48 or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]{1,3})?',header):
        raise ValueError('Missing or invalid provider cost')
    try:
        with localcontext() as ctx:
            ctx.prec=60
            units=Decimal(header)*SCALE
            if not 0 <= units <= CAP:
                raise ValueError('Provider cost out of range')
            actual=int(units.to_integral_value(rounding=ROUND_CEILING))
            rated=int((units*(10000+bps)/10000).to_integral_value(rounding=ROUND_CEILING))
    except InvalidOperation as exc:
        raise ValueError('Invalid provider cost') from exc
    return actual, rated


def payload(data, policies):
    if not isinstance(data,dict) or not isinstance(data.get('model'),str):
        raise Denied(400,'A model alias and messages are required')
    policy=policies.get(data['model'])
    if not policy:
        raise Denied(404,'Unknown model alias')
    if {k for k,v in data.items() if v is not None} & {'tools','tool_choice','functions','function_call','parallel_tool_calls',
                    'modalities','audio','attachments','response_format'}:
        raise Denied(400,'This gateway supports plain-text chat only')
    messages=data.get('messages')
    if not isinstance(messages,list) or not 1<=len(messages)<=96:
        raise Denied(400,'Provide between 1 and 96 messages')
    out=[]
    chars=0
    for item in messages:
        if not isinstance(item,dict) or item.get('role') not in ('system','developer','user','assistant'):
            raise Denied(400,'Unsupported message role')
        text=item.get('content')
        if isinstance(text,list):
            if not text or any(not isinstance(part,dict) or part.get('type')!='text'
                      or not isinstance(part.get('text'),str) for part in text):
                raise Denied(400,'Only plain text is supported')
            text=''.join(part['text'] for part in text)
        if not isinstance(text,str):
            raise Denied(400,'Only plain text is supported')
        try:
            chars+=len(text.encode('utf-8'))
        except UnicodeError as exc:
            raise Denied(400,'Invalid UTF-8 text') from exc
        out.append({'role':item['role'],'content':text})
    if chars>policy['max_input_bytes']:
        raise Denied(413,'Message text exceeds the configured input limit')
    stream=data.get('stream',False)
    if type(stream) is not bool or type(data.get('n',1)) is not int or data.get('n',1)!=1:
        raise Denied(400,'Expected one choice and a boolean stream setting')
    cap=policy['max_output_tokens']
    count=data.get('max_completion_tokens') or data.get('max_tokens') or cap
    if type(count) is not int or count<1:
        raise Denied(400,'Invalid token limit')
    filtered={'model':data['model'],'messages':out,policy['token_field']:min(count,cap),'stream':False}
    # Explicit allowlist. Never forward caller-provided URLs, headers, metadata, credentials,
    # provider-routing, timeout, fallback, retries, billing overrides, or unknown options.
    for key, lo, hi in [('temperature',0,2),('top_p',0,1),('frequency_penalty',-2,2),('presence_penalty',-2,2)]:
        x=data.get(key)
        if x is not None:
            if type(x) not in (int,float) or not lo<=x<=hi:
                raise Denied(400,f'Invalid {key}')
            filtered[key]=x
    stop=data.get('stop')
    if stop is not None:
        if isinstance(stop,str):
            stop=[stop]
        if not isinstance(stop,list) or not 1<=len(stop)<=4 or any(not isinstance(s,str) or not 1<=len(s)<=128 for s in stop):
            raise Denied(400,'Invalid stop sequences')
        filtered['stop']=stop
    opts=data.get('stream_options')
    usage=isinstance(opts,dict) and opts.get('include_usage') is True
    return filtered,stream,usage,policy


def safe_completion(value, alias):
    if not isinstance(value,dict) or not isinstance(value.get('id'),str):
        raise ValueError('Malformed response')
    choices=value.get('choices')
    if not isinstance(choices,list) or len(choices)!=1 or not isinstance(choices[0],dict):
        raise ValueError('Malformed choices')
    choice=choices[0]
    message=choice.get('message')
    if not isinstance(message,dict) or not isinstance(message.get('content'),(str,type(None))):
        raise ValueError('Unsupported provider response')
    base={k:value[k] for k in ('id','created') if k in value}
    base.update(object='chat.completion',model=alias,choices=[{'index':0,'message':{'role':'assistant',
                  'content':message.get('content') or ''},'finish_reason':choice.get('finish_reason') or 'stop'}])
    usage=value.get('usage')
    if isinstance(usage,dict):
        base['usage']={key:usage[key] for key in ('prompt_tokens','completion_tokens','total_tokens')
                       if type(usage.get(key)) is int}
    return base


def as_sse(completion, include_usage):
    base={k:completion[k] for k in ('id','created','model') if k in completion}
    base['object']='chat.completion.chunk'
    choice=completion['choices'][0]
    for delta,reason in ((choice['message'],None),({},choice['finish_reason'])):
        event=dict(base, choices=[{'index':0,'delta':delta,'finish_reason':reason}])
        if include_usage:
            event['usage']=None
        yield 'data: '+json.dumps(event,ensure_ascii=True,separators=(',',':'))+'\n\n'
    if include_usage and 'usage' in completion:
        yield 'data: '+json.dumps(dict(base,choices=[],usage=completion['usage']),separators=(',',':'))+'\n\n'
    yield 'data: [DONE]\n\n'
