import asyncio
from contextlib import asynccontextmanager
import hmac
import json
import os
import re
import secrets
from threading import Lock
from time import monotonic, perf_counter
from pathlib import Path
from typing import Annotated
from fastapi import Depends, FastAPI, Header, Request, WebSocket, WebSocketDisconnect
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
import bcrypt
import httpx
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from .db import make_engine, migrate
from .invoices import InvoiceError
from .models import Agent, Run, now
from .inference import (MODEL_ID_PATTERN, REQUEST_TIMEOUT, InferenceConfigurationError, bounded_request,
                        configured_model, provider_failure, public_completion, save_model)
from .schemas import (AcceptCall, Availability, DelegateCall, DiscoverCall, ResultCall,
                      ReviewCall, RunCreate, ToolCall, VerifyCall, RunSnapshot, RunSummary, AgentProfile, ActivityOut,
                      ModelSettings, ScenarioRun, ScenarioAuditCall, AgentEdit, Login)
from .seed import seed
from .service import Network, RuleError, assignment_mode, fixture, public
from .worker import Worker

LOCAL = Path(os.getenv('LOCAL_DIR', '.local'))
engine = make_engine()
Sessions = sessionmaker(engine, expire_on_commit=False)
credentials = None
worker = None
SESSION_COOKIE = 'trustmesh_session'
SESSION_SECONDS = 8 * 60 * 60
browser_sessions: dict[str, float] = {}
session_lock = Lock()

@asynccontextmanager
async def lifespan(app):
    global credentials, worker
    credentials = json.loads((LOCAL / 'credentials.json').read_text())
    with session_lock:
        browser_sessions.clear()
    migrate(engine)
    with Sessions.begin() as db:
        seed(db, credentials)
    worker = Worker(Sessions, credentials, LOCAL / 'n8n-api-key')
    # SQLAlchemy uses synchronous transactions. Keep its monitor on a separate
    # thread/event loop: waiting for an HTTP transaction's row lock on this
    # server's event loop would prevent the request dependency from committing.
    task = asyncio.create_task(asyncio.to_thread(lambda: asyncio.run(worker.loop())))
    yield
    worker.running = False
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=20)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        task.cancel()

app = FastAPI(title='TrustMesh Network', version='1.0.0', lifespan=lifespan,
              description='Synthetic invoice agent network. Operator and per-agent authentication are separate. Integer USD cents throughout.')

@app.exception_handler(RuleError)
async def rule_error(_, exc):
    return JSONResponse(status_code=exc.status, content={'detail': exc.message})

@app.exception_handler(InvoiceError)
async def invoice_error(_, exc):
    return JSONResponse(status_code=422, content={'detail': str(exc)})

@app.exception_handler(ValidationError)
async def schema_error(_, exc):
    return JSONResponse(status_code=422, content={'detail': 'Structured output failed schema validation', 'errors': json.loads(exc.json(include_url=False, include_input=False))})

@app.exception_handler(RequestValidationError)
async def request_schema_error(request, exc):
    if request.url.path == '/auth/login':
        return JSONResponse(status_code=422, content={'detail': 'Enter a valid email and password.'})
    return await request_validation_exception_handler(request, exc)

def db_session():
    with Sessions() as db:
        try:
            yield db
            db.commit()
        except RuleError:
            # Rejected impersonation/review/late-action evidence must survive.
            db.commit()
            raise
        except Exception:
            db.rollback()
            raise

# Commit before the response is sent: a returned run ID must immediately exist
# for the browser's GET and WebSocket requests, including across connections.
DB = Annotated[object, Depends(db_session, scope='function')]

def browser_authenticated(token):
    if not token:
        return False
    with session_lock:
        expires = browser_sessions.get(token, 0)
        if expires <= monotonic():
            browser_sessions.pop(token, None)
            return False
        return True

def same_origin(request):
    if request.method not in {'GET', 'HEAD'} and request.headers.get('X-TrustMesh') != 'operator':
        raise RuleError('Same-origin operator action header required', 403)
    origin = request.headers.get('origin')
    if origin and origin != f'{request.url.scheme}://{request.headers.get("host")}':
        # Nginx preserves host and forwards scheme; local demo is plain HTTP.
        raise RuleError('Cross-origin operator requests are forbidden', 403)

def operator(request: Request, x_operator_key: str = Header(default='')):
    internal_key = credentials and hmac.compare_digest(x_operator_key, credentials['operator'])
    if not internal_key and not browser_authenticated(request.cookies.get(SESSION_COOKIE)):
        raise RuleError('Sign in to continue.', 401)
    same_origin(request)

Operator = Depends(operator)

@app.get('/auth/session')
def session_status(request: Request):
    return JSONResponse({'authenticated': browser_authenticated(request.cookies.get(SESSION_COOKIE))},
                        headers={'Cache-Control': 'no-store'})

@app.post('/auth/login')
def login(body: Login, request: Request):
    same_origin(request)
    password_hash = (credentials or {}).get('owner_hash')
    password = body.password.encode()
    verified = bool(password_hash and len(password) <= 72 and bcrypt.checkpw(password, password_hash.encode()))
    if not verified or not hmac.compare_digest(body.email.lower().encode(), credentials['owner_email'].lower().encode()):
        raise RuleError('Incorrect email or password.', 401)
    token = secrets.token_urlsafe(32)
    current = monotonic()
    with session_lock:
        for expired in [key for key, expires in browser_sessions.items() if expires <= current]:
            browser_sessions.pop(expired, None)
        browser_sessions.pop(request.cookies.get(SESSION_COOKIE), None)
        browser_sessions[token] = current + SESSION_SECONDS
    response = JSONResponse({'authenticated': True}, headers={'Cache-Control': 'no-store'})
    response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite='strict',
                        secure=request.url.scheme == 'https')
    return response

@app.post('/auth/logout')
def logout(request: Request):
    same_origin(request)
    with session_lock:
        browser_sessions.pop(request.cookies.get(SESSION_COOKIE), None)
    response = JSONResponse({'authenticated': False}, headers={'Cache-Control': 'no-store'})
    response.delete_cookie(SESSION_COOKIE, httponly=True, samesite='strict')
    return response

def principal(db: DB, authorization: str = Header(default='')):
    token = authorization.removeprefix('Bearer ') if authorization.startswith('Bearer ') else ''
    return Network(db).authenticate(token)

Actor = Annotated[str, Depends(principal)]

@app.get('/health')
def health(db: DB):
    db.execute(select(1))
    return {'status': 'ok', 'database': 'ready', 'worker': 'ready' if worker and worker.healthy else 'unavailable',
            'worker_message': worker.reason if worker else 'Starting', 'mode_default': 'live',
            'live_available': live_enabled(), 'n8n_version': '3.7.6'}

def live_enabled(model=None):
    model = configured_model(LOCAL) if model is None else model
    return bool(os.getenv('OPENROUTER_API_KEY') and re.fullmatch(MODEL_ID_PATTERN, model))

def model_for_run(mode):
    if mode != 'live':
        return None
    model = configured_model(LOCAL)
    if not live_enabled(model):
        raise RuleError('Live AI needs an OpenRouter API key in .env and a model ID in Settings.', 422)
    return model

def task_presets():
    presets = json.loads((Path(__file__).resolve().parents[2] / 'fixtures/tasks.json').read_text())
    for task in presets:
        if 'documents' not in task:
            task['documents'] = fixture()
    return presets

@app.get('/settings', dependencies=[Operator])
def get_settings():
    return {'tasks': task_presets(), 'model': configured_model(LOCAL),
            'has_api_key': bool(os.getenv('OPENROUTER_API_KEY')), 'n8n_port': int(os.getenv('N8N_PORT', '5678')),
            'n8n_portal_url': os.getenv('N8N_PORTAL_URL') or None}

@app.put('/settings/model', dependencies=[Operator])
def update_model(body: ModelSettings):
    model = body.model.strip()
    if model and not re.fullmatch(MODEL_ID_PATTERN, model):
        raise RuleError('Enter an OpenRouter model ID in the form author/model.', 422)
    save_model(LOCAL, model)
    return {'model': model}

@app.get('/fixture', dependencies=[Operator])
def get_fixture():
    return fixture()

@app.post('/runs', status_code=202, response_model=RunSnapshot, dependencies=[Operator])
def start(body: RunCreate, db: DB):
    model = model_for_run(body.mode)
    task = next((task for task in task_presets() if task['id'] == body.task_id), None) if body.task_id else None
    documents = [d.model_dump() for d in body.documents] if body.documents is not None else task['documents'] if task else None
    return Network(db).create_run(documents, body.mode, body.checkpoint, model=model,
                                  task_name=task['name'] if task else None)

@app.get('/runs', response_model=list[RunSummary], dependencies=[Operator])
def runs(db: DB):
    return [public(r) for r in db.scalars(select(Run).order_by(Run.created_at.desc()).limit(100))]

@app.get('/runs/{run_id}', response_model=RunSnapshot, dependencies=[Operator])
def get_run(run_id: str, db: DB):
    return Network(db).snapshot(run_id)

@app.get('/runs/{run_id}/export', dependencies=[Operator])
def export_run(run_id: str, db: DB):
    return JSONResponse(Network(db).snapshot(run_id), headers={'Content-Disposition': f'attachment; filename="trustmesh-{run_id}.json"'})

@app.post('/runs/{run_id}/stop', response_model=RunSnapshot, dependencies=[Operator])
def stop_run(run_id: str, db: DB):
    return Network(db).stop(run_id)

@app.post('/runs/{run_id}/release', dependencies=[Operator])
def release_run(run_id: str, db: DB):
    return Network(db).release(run_id)

@app.post('/runs/{run_id}/retry', status_code=202, response_model=RunSnapshot, dependencies=[Operator])
def retry_run(run_id: str, db: DB):
    net = Network(db)
    previous = net.run(run_id)
    if previous.status in {'running', 'stopping'}:
        raise RuleError('Stop or finish the current run before retrying')
    return net.create_run(previous.documents, previous.mode, False, previous.scenario,
                          model=model_for_run(previous.mode), task_name=net.run_options(previous).get('task_name'))

@app.get('/agents', response_model=list[AgentProfile], dependencies=[Operator])
def agents(db: DB, include_test: bool = False):
    return Network(db).profiles(include_test)

@app.get('/agents/{agent_id}', response_model=AgentProfile, dependencies=[Operator])
def agent(agent_id: str, db: DB):
    profile = next((a for a in Network(db).profiles(include_test=True) if a['id'] == agent_id), None)
    if not profile: raise RuleError('Agent not found', 404)
    return profile

@app.patch('/agents/{agent_id}/availability', dependencies=[Operator])
def availability(agent_id: str, body: Availability, db: DB):
    Network(db).agent(agent_id).available = body.available
    return {'id': agent_id, 'available': body.available}

@app.patch('/agents/{agent_id}', response_model=AgentProfile, dependencies=[Operator])
def edit_agent(agent_id: str, body: AgentEdit, db: DB):
    return Network(db).edit_agent(agent_id, body)

@app.post('/agents/restore', dependencies=[Operator])
def restore_agents(db: DB):
    for agent in db.scalars(select(Agent)):
        agent.available = True
    return {'restored': True, 'history': 'preserved'}

@app.post('/scenarios/{name}', status_code=202, response_model=RunSnapshot, dependencies=[Operator])
def scenario(name: str, db: DB, body: ScenarioRun | None = None):
    if name not in {'impersonation', 'fake-reviews', 'bad-work'}:
        raise RuleError('Unknown local scenario', 404)
    mode = body.mode if body else 'local'
    documents = [source.model_dump() for source in body.documents] if body and body.documents and name == 'bad-work' else None
    return Network(db).create_run(documents, mode, scenario=name, model=model_for_run(mode))

@app.get('/runs/{run_id}/events', response_model=list[ActivityOut], dependencies=[Operator])
def events(run_id: str, db: DB, after: int = 0):
    net = Network(db)
    net.run(run_id)
    return net.events(run_id, max(0, after))

@app.websocket('/runs/{run_id}/events')
async def event_stream(ws: WebSocket, run_id: str, after: int = 0):
    internal_key = credentials and hmac.compare_digest(ws.headers.get('x-operator-key', ''), credentials['operator'])
    token = ws.cookies.get(SESSION_COOKIE)
    if not internal_key and not browser_authenticated(token):
        await ws.close(code=4401)
        return
    origin = ws.headers.get('origin')
    scheme = 'https' if ws.url.scheme == 'wss' else 'http'
    if origin and origin != f'{scheme}://{ws.headers.get("host")}':
        await ws.close(code=4403)
        return
    def exists():
        with Sessions() as db:
            return db.get(Run, run_id) is not None
    if not await asyncio.to_thread(exists):
        await ws.close(code=4404)
        return
    await ws.accept()
    cursor = max(0, after)
    try:
        while True:
            if not internal_key and not browser_authenticated(token):
                await ws.close(code=4401)
                return
            def recovered_events():
                with Sessions() as db:
                    return Network(db).events(run_id, cursor)
            batch = await asyncio.to_thread(recovered_events)
            for event in batch:
                await ws.send_json(event)
                cursor = event['seq']
            if not batch:
                await ws.send_json({'type': 'heartbeat', 'after': cursor})
            await asyncio.sleep(.4)
    except (WebSocketDisconnect, RuntimeError):
        return

@app.post('/tools/accept')
def accept(body: AcceptCall, actor: Actor, db: DB):
    return Network(db).accept(actor, body)

@app.post('/tools/checkpoint')
def checkpoint(body: ToolCall, actor: Actor, db: DB):
    return Network(db).checkpoint(actor, body)

@app.post('/tools/extract')
def extraction(body: ToolCall, actor: Actor, db: DB):
    return Network(db).tool(actor, body, 'extract')

@app.post('/tools/inputs')
def read_inputs(body: ToolCall, actor: Actor, db: DB):
    return Network(db).read_inputs(actor, body)

@app.post('/tools/calculate')
def calculation(body: ToolCall, actor: Actor, db: DB):
    return Network(db).tool(actor, body, 'calculate')

@app.post('/tools/reference')
def reference(body: ToolCall, actor: Actor, db: DB):
    return Network(db).tool(actor, body, 'reference')

@app.post('/tools/result')
def result(body: ResultCall, actor: Actor, db: DB):
    return Network(db).result(actor, body)

@app.post('/tools/discover')
def discovery(body: DiscoverCall, actor: Actor, db: DB):
    return Network(db).discover(actor, body)

@app.post('/tools/delegate')
def delegation(body: DelegateCall, actor: Actor, db: DB):
    return Network(db).delegate(actor, body)

@app.post('/tools/verify')
def verification(body: VerifyCall, actor: Actor, db: DB):
    return Network(db).verify(actor, body)

@app.post('/tools/review')
def review(body: ReviewCall, actor: Actor, db: DB):
    return Network(db).review(actor, body)

@app.post('/tools/test-observation')
def observe(body: ToolCall, actor: Actor, db: DB):
    return Network(db).observe(actor, body)

@app.post('/tools/scenario-audit')
def scenario_audit(body: ToolCall, actor: Actor, db: DB):
    return Network(db).scenario_audit(actor, body)

@app.post('/tools/complete-scenario-audit')
def complete_scenario_audit(body: ScenarioAuditCall, actor: Actor, db: DB):
    return Network(db).complete_scenario_audit(actor, body)

def inference_assignment(run_id, attempt_id, event=None, details=None):
    with Sessions.begin() as db:
        net = Network(db)
        run = net.run(run_id)
        attempt = net.attempt(run, attempt_id)
        actor = net.agent(attempt.actor_id)
        if (run.stop_requested or run.status != 'running' or assignment_mode(run, actor) != 'live'
                or attempt.status not in {'active', 'submitted'} or not attempt.execution_id):
            raise RuleError('Inference requires an active Live AI assignment.', 409)
        model = net.run_options(run).get('model') or ''
        if event:
            details = details or {}
            summary = {
                'model_requested': f'{actor.name} requested a model response',
                'model_tool_selected': f'{actor.name} selected {len(details.get("tools", []))} scoped tool call(s)',
                'model_answered': f'{actor.name} received a model response',
            }[event]
            net.emit(run, actor.id, event, summary,
                     {'attempt_id': attempt.id, 'model': model, 'execution_id': attempt.execution_id, **details})
        return model


def record_inference_failure(run_id, attempt_id, message):
    with Sessions.begin() as db:
        net = Network(db)
        run = net.run(run_id)
        attempt = net.attempt(run, attempt_id)
        if run.status == 'running' and not run.stop_requested:
            run.status, run.finished_at, run.error = 'failed', now(), message
            net.emit(run, attempt.actor_id, 'worker_failed', message, {'attempt_id': attempt_id}, 'failed')
            if run.scenario and not run.evidence:
                net.scenario_evidence(run)


@app.post('/internal/openrouter/v1/chat/completions', include_in_schema=False)
async def model_gateway(request: Request, authorization: str = Header(default='')):
    if not credentials or not hmac.compare_digest(authorization, 'Bearer '+credentials['model_gateway']):
        raise RuleError('Inference gateway authentication required', 401)
    raw = await request.json()
    context = raw.get('trustmesh_assignment') if isinstance(raw, dict) else None
    if not isinstance(context, dict):
        raise RuleError('Inference request is missing its assignment. Reimport the current n8n workflows.', 422)
    run_id, attempt_id = context.get('run_id'), context.get('attempt_id')
    if not all(isinstance(value, str) and len(value) <= 64 for value in (run_id, attempt_id)):
        raise RuleError('Invalid inference assignment', 422)
    model = await asyncio.to_thread(inference_assignment, run_id, attempt_id, 'model_requested')
    try:
        key = os.getenv('OPENROUTER_API_KEY') or ''
        body = bounded_request(raw, model=model, configured=bool(key))
        started = perf_counter()
        async with asyncio.timeout(REQUEST_TIMEOUT):
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                response = await client.post('https://openrouter.ai/api/v1/chat/completions', json=body,
                                             headers={'Authorization': 'Bearer '+key})
        if response.status_code != 200:
            raise RuleError(provider_failure(response.status_code), 502)
        payload = response.json()
        if not isinstance(payload, dict) or payload.get('error') or not payload.get('choices'):
            raise RuleError('OpenRouter returned no usable model response.', 502)
        completion = public_completion(payload)
        allowed_tools = {tool.get('function', {}).get('name') for tool in body.get('tools', [])}
        selected_tools = [call.get('function', {}).get('name') for choice in completion['choices']
                          for call in (choice['message'].get('tool_calls') or [])]
        selected_tools = [name for name in selected_tools if isinstance(name, str) and name in allowed_tools]
        event = 'model_tool_selected' if selected_tools else 'model_answered'
        await asyncio.to_thread(inference_assignment, run_id, attempt_id, event,
                                {'tools': selected_tools, 'duration_ms': round((perf_counter() - started) * 1000)})
        return completion
    except InferenceConfigurationError as exc:
        error = RuleError(str(exc), 422)
    except (TimeoutError, httpx.TimeoutException):
        error = RuleError('OpenRouter took more than 40 seconds. Retry or choose a faster model in Settings.', 502)
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        error = RuleError('OpenRouter could not be reached or returned an invalid response.', 502)
    except RuleError as exc:
        error = exc
    await asyncio.to_thread(record_inference_failure, run_id, attempt_id, error.message)
    raise error
