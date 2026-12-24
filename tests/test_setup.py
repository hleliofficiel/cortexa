import pytest
from werkzeug.datastructures import MultiDict
from setup_portal import form_config
from setup_values import validate_identity


def fixture():
    return MultiDict(dict(domain='cortexa.example.test',extra_tls_port='8443',initial='0.50',daily='3',monthly='25',rows='1',
       m0_alias='openai-luna',m0_credential='OPENAI_API_KEY',m0_model='gpt-6-luna',m0_enabled='on',m0_hold_usd='0.10',
       m0_markup_bps='1500',m0_max_input_bytes='24000',m0_max_output_tokens='1200',m0_token_field='max_completion_tokens',
       OPENAI_API_KEY='fixture-not-a-real-secret'))


def test_setup_builds_typed_config_without_credentials():
    cfg,keys=form_config(fixture())
    assert cfg['extra_tls_port']==8443 and cfg['models'][0]['model']=='openai/gpt-6-luna'
    assert 'OPENAI_API_KEY' not in cfg
    assert keys=={'OPENAI_API_KEY':'fixture-not-a-real-secret'}


@pytest.mark.parametrize(('field','bad'), [('domain','example.test/other'),('extra_tls_port','22'),
   ('m0_model','https://other.test'),('m0_hold_usd','0'),('m0_markup_bps','-1'),('registration','on')])
def test_setup_rejects_invalid_or_incomplete_values(field,bad):
    data=fixture();data[field]=bad
    with pytest.raises(ValueError): form_config(data)


def test_identity_password_and_user_values():
    user=dict(identity_operation='create-temporary',username='qa-tester',email='tester@example.test')
    assert validate_identity(user,{'USER_INITIAL_PASSWORD':'Fixture0123!yes'})[0]==user
    with pytest.raises(ValueError): validate_identity(dict(user,username='platform-operator'),{'USER_INITIAL_PASSWORD':'Fixture0123!yes'})
    with pytest.raises(ValueError): validate_identity(dict(user,username='qa-test'),{'USER_INITIAL_PASSWORD':'weak'})
