import json

import pytest

from ledger import Denied
from meter import amount, as_sse, bill, payload, safe_completion

POLICY={'demo':dict(hold=100000,markup_bps=1500,max_input_bytes=512,
                    max_output_tokens=100,token_field='max_tokens',allow_zero_cost=False)}
BODY={'model':'demo','messages':[{'role':'user','content':'Hi'}]}


@pytest.mark.parametrize(('header','bps','expected'),[
  ('0.001234567',1500,(1235,1420)),('2e-7',0,(1,1)),('0',200,(0,0)),('1.000000',10000,(1000000,2000000))])
def test_meter_rounds_provider_cost_and_markup(header,bps,expected):
    assert bill(header,bps)==expected


@pytest.mark.parametrize('bad',[None,'','NaN','-0.1','inf','1e999','1\n2'])
def test_meter_rejects_absent_or_invalid_cost(bad):
    with pytest.raises(ValueError):
        bill(bad,1000)


def test_usd_precision():
    assert amount('-0.000001')==-1
    assert amount('',True) is None
    with pytest.raises(ValueError): amount('1.0000001')
    with pytest.raises(ValueError): amount(0.001)


def test_whitelist_and_token_bounds():
    body,stream,usage,_=payload(dict(BODY,stream=True,stream_options={'include_usage':True},
         max_tokens=250,api_base='https://example.invalid',api_key='not-a-secret',num_retries=100),POLICY)
    assert stream and usage
    assert body==dict(BODY,max_tokens=100,stream=False)


@pytest.mark.parametrize('change',[{'model':'unknown'},{'n':2},{'stream':'true'},
  {'tools':[{}]},{'messages':[{'role':'user','content':'😀'*130}]},
  {'messages':[{'role':'user','content':[{'type':'image_url','image_url':{'url':'https://example.invalid'}}]}]}])
def test_rejected_payload(change):
    with pytest.raises(Denied): payload(dict(BODY,**change),POLICY)


def test_buffered_sse_shape():
    reply=safe_completion({'id':'demo-id','created':2,'choices':[{'message':{'content':'Hi'},'finish_reason':'stop'}],
        'usage':{'prompt_tokens':2,'completion_tokens':1,'total_tokens':3}},'demo')
    frames=list(as_sse(reply,True))
    assert json.loads(frames[0][6:])['choices'][0]['delta']['content']=='Hi'
    assert json.loads(frames[1][6:])['choices'][0]['finish_reason']=='stop'
    assert json.loads(frames[2][6:])['usage']['total_tokens']==3
    assert frames[-1]=='data: [DONE]\n\n'
