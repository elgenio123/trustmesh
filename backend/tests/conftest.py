import sys
from pathlib import Path
import pytest
from sqlalchemy.orm import sessionmaker
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import make_engine, migrate
from app.seed import AGENTS, seed
from app.service import Network, RuleError
from app.schemas import AcceptCall, ToolCall, ResultCall, DiscoverCall, DelegateCall, VerifyCall

@pytest.fixture
def network(tmp_path):
    engine = make_engine(f'sqlite:///{tmp_path}/test.sqlite')
    migrate(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    credentials = {'agents': {a[0]: f'test-only-distinct-{a[0]}-credential' for a in AGENTS}}
    with sessions() as db:
        seed(db, credentials)
        db.commit()
        yield Network(db)
        db.rollback()
    engine.dispose()

def call(run, task, **kwargs):
    return dict(run_id=run['id'] if isinstance(run, dict) else run, attempt_id=task['id'] if isinstance(task, dict) else task.id, **kwargs)

def advance(net, run_id, *, stop_at=None):
    """Test driver emulates explicit workflow HTTP steps; never used by application."""
    for _ in range(15):
        run = net.snapshot(run_id)
        if run['status'] != 'running': return run
        task = next((t for t in run['attempts'] if t['status'] == 'pending'), None)
        if not task: return run
        actor, base = task['actor_id'], call(run, task)
        net.accept(actor, AcceptCall(**base, execution_id='test-' + task['id']))
        if stop_at == task['skill']: return net.snapshot(run_id)
        action = {'extraction': 'extract', 'analysis': 'calculate', 'verification': 'reference'}[task['skill']]
        data = net.tool(actor, ToolCall(**base), action)
        if task['skill'] == 'verification':
            net.verify(actor, VerifyCall(**base, **data))
        else:
            net.result(actor, ResultCall(**base, data=data))
            skill = 'analysis' if task['skill'] == 'extraction' else 'verification'
            discovered = net.discover(actor, DiscoverCall(**base, skill=skill))
            if discovered['eligible']:
                chosen = discovered['eligible'][0]
                net.delegate(actor, DelegateCall(**base, skill=skill, target=chosen['id'],
                             discovery_id=discovered['discovery_id'], reason=f'Highest relevant score {chosen["score"]}; verified available identity'))
        net.db.commit()
    raise AssertionError('Network did not settle within 15 tasks')
