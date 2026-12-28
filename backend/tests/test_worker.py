import asyncio
from pathlib import Path
import httpx
from sqlalchemy.orm import sessionmaker
from app.worker import Worker
from app.models import Attempt
from app.schemas import AcceptCall
from conftest import call

def stopped_worker(network,tmp_path):
    run=network.create_run(checkpoint=True)
    task=run['attempts'][0]
    network.accept('mira',AcceptCall(**call(run,task),execution_id='123'))
    network.stop(run['id'])
    network.db.commit()
    key=tmp_path/'management-key';key.write_text('test-only-management-key')
    worker=Worker(sessionmaker(network.db.get_bind(),expire_on_commit=False),{},key)
    return worker,run,task

def test_confirmed_worker_stop_uses_supported_scoped_endpoint(network,tmp_path):
    worker,run,task=stopped_worker(network,tmp_path)
    seen=[]
    def handler(request):
        seen.append(request)
        return httpx.Response(200,json={'status':'canceled','stoppedAt':'2026-12-27T12:00:00Z'})
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await worker.cancel(client,task['id'])
            await worker.settle_stops()
    asyncio.run(go())
    network.db.expire_all()
    assert seen[0].url.path=='/api/v1/executions/123/stop'
    assert seen[0].headers['X-N8N-API-KEY']=='test-only-management-key'
    final=network.snapshot(run['id'])
    assert final['status']=='stopped' and final['cancellation']=='confirmed'

def test_unreachable_worker_never_reports_confirmed_termination(network,tmp_path):
    worker,run,task=stopped_worker(network,tmp_path)
    def handler(request):raise httpx.ConnectError('test worker unreachable',request=request)
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await worker.cancel(client,task['id']);await worker.settle_stops()
    asyncio.run(go());network.db.expire_all()
    final=network.snapshot(run['id'])
    assert final['status']=='stopped' and final['cancellation']=='unconfirmed'
    assert final['stop_requested'] and final['ledger']==[]

def test_waiting_execution_is_not_mistaken_for_terminated(network,tmp_path):
    worker,run,task=stopped_worker(network,tmp_path)
    def handler(request):return httpx.Response(200,json={'status':'waiting','stoppedAt':'2026-12-27T12:00:00Z'})
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await worker.cancel(client,task['id']);await worker.settle_stops()
    asyncio.run(go());network.db.expire_all()
    assert network.snapshot(run['id'])['cancellation']=='unconfirmed'

def test_unconfirmed_cancellation_retries_do_not_flood_management_api(network,tmp_path):
    worker,run,task=stopped_worker(network,tmp_path)
    calls=[]
    def handler(request):
        calls.append(request)
        raise httpx.ConnectError('test worker unreachable',request=request)
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await worker.cancel(client,task['id'])
            await worker.cancel(client,task['id'])
    asyncio.run(go())
    assert len(calls)==1


def test_success_without_handoff_does_not_leave_run_open(network, tmp_path):
    run = network.create_run()
    task = run['attempts'][0]
    network.accept('mira', AcceptCall(**call(run, task), execution_id='123'))
    network.db.commit()
    key = tmp_path / 'management-key'
    key.write_text('test-only-management-key')
    worker = Worker(sessionmaker(network.db.get_bind()), {}, key)

    async def check():
        transport = httpx.MockTransport(lambda _: httpx.Response(200, json={'status': 'success'}))
        async with httpx.AsyncClient(transport=transport) as client:
            await worker.watchdog(client)

    asyncio.run(check())
    network.db.expire_all()
    final = network.snapshot(run['id'])
    assert final['status'] == 'failed'
    assert 'before submitting a result or handing off' in final['error']
    assert final['events'][-1]['type'] == 'worker_failed'
