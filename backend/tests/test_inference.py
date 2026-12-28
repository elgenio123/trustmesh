import pytest
from app.inference import bounded_request, InferenceConfigurationError, public_completion

def test_paid_fallback_and_arbitrary_models_cannot_be_requested():
    options=dict(model='fictional/model:free',configured=True)
    request={'model':options['model'],'messages':[{'role':'user','content':'synthetic input'}],
             'models':['paid/model'],'provider':{'allow_fallbacks':True},'max_tokens':99999,'plugins':[{'id':'web'}]}
    result=bounded_request(request,**options)
    assert 'models' not in result and result['plugins']==[]
    assert result['provider']=={'allow_fallbacks':False,'max_price':{'prompt':0,'completion':0}}
    assert result['max_tokens']==2500 and result['reasoning']['exclude'] is True
    for patch in [{'model':'paid/model'}, {'configured':False}]:
        with pytest.raises(InferenceConfigurationError): bounded_request(request,**{**options,**patch})

def test_paid_model_uses_the_requested_model_without_free_price_cap():
    model = 'fictional/paid-model'
    request = {'model': model, 'messages': [{'role': 'user', 'content': 'Synthetic input'}]}
    result = bounded_request(request, model=model, configured=True)
    assert result['model'] == model
    assert result['provider'] == {'allow_fallbacks': False}

def test_wrong_model_and_streaming_rejected():
    options=dict(model='fictional/model:free',configured=True)
    with pytest.raises(InferenceConfigurationError): bounded_request({'model':'other:free'},**options)
    with pytest.raises(InferenceConfigurationError): bounded_request({'model':options['model'],'stream':True},**options)

def test_private_reasoning_does_not_enter_agent_or_public_output():
    result=public_completion({'id':'test','choices':[{'message':{'role':'assistant','content':'Public output',
                            'reasoning':'PRIVATE','reasoning_details':[1],'tool_calls':[]}}], 'provider_secret':'PRIVATE'})
    assert 'PRIVATE' not in str(result)
