"""Bounded requests to OpenRouter. Provider keys stay in the backend."""
import json
import os
import re
from tempfile import NamedTemporaryFile

MODEL_ID_PATTERN = r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.:-]+$'
REQUEST_TIMEOUT = 40


class InferenceConfigurationError(ValueError):
    pass


def configured_model(local_dir):
    try:
        return json.loads((local_dir / 'model-settings.json').read_text())['model']
    except FileNotFoundError:
        return os.getenv('OPENROUTER_MODEL', '').strip()


def save_model(local_dir, model):
    with NamedTemporaryFile(mode='w', dir=local_dir, delete=False) as temp:
        path = temp.name
        json.dump({'model': model}, temp)
    try:
        os.replace(path, local_dir / 'model-settings.json')
    finally:
        if os.path.exists(path):
            os.unlink(path)


def bounded_request(body, *, model, configured):
    if not configured or not re.fullmatch(MODEL_ID_PATTERN, model):
        raise InferenceConfigurationError('Set an OpenRouter API key and model before starting Live AI.')
    if body.get('model') != model:
        raise InferenceConfigurationError('The workflow requested a different model from the one selected for this run.')
    if body.get('stream'):
        raise InferenceConfigurationError('The workflow must use non-streaming inference.')
    allowed = {'messages', 'tools', 'tool_choice', 'top_p', 'response_format', 'parallel_tool_calls'}
    output = {key: value for key, value in body.items() if key in allowed}
    if not isinstance(output.get('messages'), list) or not 1 <= len(output['messages']) <= 50:
        raise InferenceConfigurationError('A bounded message list is required.')
    if len(json.dumps(output)) > 100000:
        raise InferenceConfigurationError('The inference input is too large.')
    provider = {'allow_fallbacks': False}
    if model.endswith(':free'):
        provider['max_price'] = {'prompt': 0, 'completion': 0}
    max_tokens = body.get('max_completion_tokens') or body.get('max_tokens') or 2500
    output.update(model=model, max_tokens=max(1, min(int(max_tokens), 2500)), stream=False,
                  provider=provider, reasoning={'exclude': True}, plugins=[])
    return output


def provider_failure(status):
    messages = {
        400: 'OpenRouter rejected the request. Pick a chat model that supports tool calling.',
        401: 'OpenRouter rejected the API key. Check OPENROUTER_API_KEY in .env.',
        402: 'OpenRouter reported insufficient credits for this model.',
        403: 'OpenRouter denied access. Check the key permissions and provider settings.',
        404: 'OpenRouter found no endpoint for this model and tool request. Check the model ID and tool support.',
        429: 'OpenRouter rate limited this request. Wait and retry or choose another model.',
    }
    return messages.get(status, f'OpenRouter failed to complete the request (HTTP {status}).')


def public_completion(payload):
    output = {k: v for k, v in payload.items() if k in {'id', 'object', 'created', 'model', 'usage', 'system_fingerprint'}}
    output['choices'] = []
    for choice in payload.get('choices', []):
        message = choice.get('message', {})
        output['choices'].append({
            'index': choice.get('index', 0), 'finish_reason': choice.get('finish_reason'),
            'message': {k: v for k, v in message.items() if k in {'role', 'content', 'tool_calls', 'refusal'}},
        })
    return output
