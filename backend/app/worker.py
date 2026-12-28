"""Persistent dispatch outbox and n8n execution cancellation, not agent decisions."""
import asyncio
from datetime import datetime, timezone, timedelta
import os
import httpx
from sqlalchemy import select, or_, and_
from .models import Attempt, Run, now
from .service import Network, assignment_mode

class Worker:
    def __init__(self, sessions, credentials, management_file):
        self.sessions = sessions
        self.credentials = credentials
        self.management_file = management_file
        self.base = os.getenv('N8N_URL', 'http://n8n:5678')
        self.healthy = False
        self.reason = 'Checking n8n'
        self.running = True

    def management_key(self):
        try:
            return self.management_file.read_text().strip()
        except FileNotFoundError:
            return ''

    async def health(self, client):
        try:
            response = await client.get(f'{self.base}/healthz/readiness', timeout=3)
            self.healthy = response.status_code == 200
        except httpx.HTTPError:
            self.healthy = False
        self.reason = 'n8n ready' if self.healthy else 'n8n unavailable; inspect docker compose logs n8n, then Retry'

    async def send(self, client, task_id):
        with self.sessions.begin() as db:
            task = db.get(Attempt, task_id)
            net = Network(db)
            run = net.run(task.run_id)
            if run.stop_requested or run.status != 'running' or task.dispatch != 'pending':
                return
            task.dispatch, task.updated_at = 'sending', now()
            actor = net.agent(task.actor_id)
            # Registered path, never a model/user callback URL.
            path = actor.workflow
            body = {'run_id': run.id, 'attempt_id': task.id, 'mode': assignment_mode(run, actor)}
            if body['mode'] == 'live':
                body['model'] = net.run_options(run).get('model')
            token = self.credentials['dispatch'][actor.id]
        try:
            response = await client.post(f'{self.base}/webhook/{path}', json=body,
                                         headers={'X-Dispatch-Key': token}, timeout=8)
            response.raise_for_status()
            with self.sessions.begin() as db:
                task = db.get(Attempt, task_id)
                task.dispatch = 'sent'
        except httpx.HTTPError:
            with self.sessions.begin() as db:
                task = db.get(Attempt, task_id)
                net = Network(db)
                run = net.run(task.run_id)
                task.dispatch = 'failed'
                if not run.stop_requested and run.status == 'running':
                    run.status, run.finished_at = 'failed', now()
                    run.error = 'The n8n webhook did not acknowledge dispatch. Check worker health and workflow publication, then Retry as a new run.'
                    net.emit(run, 'network', 'worker_failed', run.error, {'attempt_id': task.id}, 'failed')
                    if run.scenario and not run.evidence:
                        net.scenario_evidence(run)

    async def cancel(self, client, task_id):
        with self.sessions.begin() as db:
            task = db.get(Attempt, task_id)
            execution = task.execution_id
            if task.cancel_status == 'unconfirmed' and (datetime.now(timezone.utc) - datetime.fromisoformat(task.updated_at)).total_seconds() < 15:
                return
        status = 'unconfirmed'
        key = self.management_key()
        if execution and key:
            try:
                response = await client.post(f'{self.base}/api/v1/executions/{execution}/stop',
                                             headers={'X-N8N-API-KEY': key, 'Idempotency-Key': f'trustmesh-stop-{task_id}'}, timeout=5)
                if response.status_code == 200:
                    data = response.json()
                    if data.get('status') in {'canceled', 'success', 'error', 'crashed'}:
                        status = 'confirmed'
                if status != 'confirmed':
                    check = await client.get(f'{self.base}/api/v1/executions/{execution}', headers={'X-N8N-API-KEY': key}, timeout=5)
                    if check.status_code == 200 and check.json().get('status') in {'canceled', 'success', 'error', 'crashed'}:
                        status = 'confirmed'
            except (httpx.HTTPError, ValueError):
                pass
        with self.sessions.begin() as db:
            task = db.get(Attempt, task_id)
            net = Network(db)
            run = net.run(task.run_id)
            task.updated_at = now()
            if task.cancel_status != status:
                task.cancel_status = status
                net.emit(run, 'network', 'cancellation',
                         'Worker termination confirmed' if status == 'confirmed' else
                         'Work revoked; worker termination unconfirmed · worker or management API unavailable',
                         {'attempt_id': task.id, 'status': status}, status)

    async def settle_stops(self):
        with self.sessions.begin() as db:
            for run in db.scalars(select(Run).where(Run.stop_requested.is_(True), Run.status == 'stopping')):
                tasks = list(db.scalars(select(Attempt).where(Attempt.run_id == run.id)))
                pending = any(x.cancel_status in {'pending', 'awaiting_registration'} for x in tasks)
                if not pending:
                    run.status, run.finished_at = 'stopped', now()
                    run.cancellation = 'confirmed' if all(x.cancel_status in {'confirmed', 'not_started'} for x in tasks) else 'unconfirmed'
                    Network(db).emit(run, 'network', 'run_stopped',
                                     'Run stopped · all worker termination confirmed' if run.cancellation == 'confirmed' else
                                     'Run stopped · permissions revoked; worker termination remains unconfirmed',
                                     {'cancellation': run.cancellation})

    async def watchdog(self, client):
        with self.sessions.begin() as db:
            checks = list(db.execute(select(Attempt.id, Attempt.run_id, Attempt.execution_id, Attempt.execution_finished)
                                     .join(Run).where(Run.status == 'running', Attempt.status.in_(['active', 'submitted']),
                                                      Attempt.execution_id.is_not(None))))
        key = self.management_key()
        for task_id, run_id, execution_id, finished in checks:
            state = 'success' if finished else None
            if key and not finished:
                try:
                    response = await client.get(f'{self.base}/api/v1/executions/{execution_id}', headers={'X-N8N-API-KEY': key}, timeout=3)
                    if response.status_code == 200:
                        state = response.json().get('status')
                except httpx.HTTPError:
                    pass
            with self.sessions.begin() as db:
                net = Network(db)
                run = net.run(run_id)
                task = db.get(Attempt, task_id)
                if run.status != 'running' or task.status not in {'active', 'submitted'}:
                    continue
                finished = state in {'success', 'error', 'canceled', 'crashed'}
                age = (datetime.now(timezone.utc) - datetime.fromisoformat(task.updated_at)).total_seconds()
                if finished or age > 140:
                    task.execution_finished = finished
                    run.status, run.finished_at = 'failed', now()
                    name = net.agent(task.actor_id).name
                    if state == 'success':
                        run.error = f'{name} finished its workflow before submitting a result or handing off. Retry starts a new run.'
                    elif not finished:
                        run.error = f'{name} did not finish within the workflow time limit.'
                    else:
                        run.error = f'{name} stopped with n8n status {state}. Open the n8n portal in Settings and inspect execution {execution_id}.'
                    net.emit(run, task.actor_id, 'worker_failed', run.error, {'attempt_id': task.id, 'worker_status': state or 'unreachable'}, 'failed')
                    if run.scenario and not run.evidence:
                        net.scenario_evidence(run)

    async def loop(self):
        # Recovery after process restart: unacknowledged dispatch may be retried;
        # accept binds a task to its first execution and prevents duplicate work.
        with self.sessions.begin() as db:
            for task in db.scalars(select(Attempt).where(Attempt.dispatch == 'sending', Attempt.execution_id.is_(None))):
                task.dispatch = 'pending'
        tick = 0
        async with httpx.AsyncClient() as client:
            while self.running:
                try:
                    if tick % 10 == 0:
                        await self.health(client)
                        await self.watchdog(client)
                    with self.sessions.begin() as db:
                        pending = list(db.scalars(select(Attempt.id).join(Run).where(Attempt.dispatch == 'pending', Run.status == 'running', Run.stop_requested.is_(False))))
                        cancellation = list(db.scalars(select(Attempt.id).join(Run).where(Run.stop_requested.is_(True), or_(Attempt.cancel_status == 'pending', and_(Attempt.cancel_status == 'unconfirmed', Attempt.updated_at < (datetime.now(timezone.utc) - timedelta(seconds=15)).isoformat())))))
                        # If dispatch never registered, do not claim confirmed termination.
                        for task in db.scalars(select(Attempt).join(Run).where(Run.stop_requested.is_(True), Attempt.cancel_status == 'awaiting_registration')):
                            if (datetime.now(timezone.utc) - datetime.fromisoformat(task.updated_at)).total_seconds() > 10:
                                task.cancel_status = 'unconfirmed'
                    await asyncio.gather(*(self.send(client, i) for i in pending), *(self.cancel(client, i) for i in cancellation))
                    await self.settle_stops()
                except Exception:
                    # No raw worker exceptions or request headers enter public activity.
                    self.healthy, self.reason = False, 'Worker monitor error; inspect server logs'
                    import logging
                    logging.getLogger(__name__).exception('Worker monitor error')
                tick += 1
                await asyncio.sleep(.5)
