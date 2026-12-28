from copy import deepcopy
import pytest
from sqlalchemy import select, func
from app.invoices import extract, calculate, InvoiceError
from app.reference import reference_report, compare
from app.schemas import AcceptCall, ToolCall, ResultCall, DelegateCall, DiscoverCall, ReviewCall, VerifyCall, AgentEdit
from app.models import Agent, Artifact, Attempt, Capability, Permission, ReputationEvent, Review, Run
from app.service import RuleError, fixture
from app.policy import displayed_score, rank
from conftest import advance, call

def test_exact_fixture_and_changed_input(network):
    assert network.score('atlas', 'analysis') == 0
    run = network.create_run()
    final = advance(network, run['id'])
    result = final['result']
    assert final['status'] == 'completed'
    assert (result['document_count'], result['unique_count'], result['gross_cents'], result['excluded_cents'], result['total_cents']) == (4, 3, 158800, 34000, 124800)
    assert result['categories'] == {'Workspace': 72000, 'Printing': 34000, 'Transport': 18800}
    assert [x['actor_id'] for x in final['artifacts']] == ['mira', 'atlas', 'iris']
    assert result['duplicates'] == [{'source':'D', 'duplicate_of':'B', 'invoice':'INV-102', 'amount_cents':34000}]
    docs = fixture()
    docs[0]['text'] = docs[0]['text'].replace('Quantity: 3', 'Quantity: 4')
    changed = advance(network, network.create_run(docs)['id'])
    assert changed['result']['total_cents'] == 148800
    assert all(x['delta'] == 2 for x in final['ledger'])
    assert network.score('atlas', 'analysis') == 4

def test_alternate_and_no_candidate(network):
    network.agent('atlas').available = False
    run = advance(network, network.create_run()['id'])
    assert run['status'] == 'completed'
    assert [x['actor_id'] for x in run['attempts']] == ['mira', 'reed', 'iris']
    network.agent('reed').available = False
    run = advance(network, network.create_run()['id'])
    assert run['status'] == 'blocked' and 'No eligible analysis' in run['error']
    event = next(e for e in run['events'] if e['type'] == 'discovery')
    assert len(event['data']['excluded']) == 2
    assert not event['data']['eligible']

def test_conflicting_duplicate_requires_review(network):
    docs = fixture()
    docs[3]['text'] = docs[3]['text'].replace('Quantity: 8', 'Quantity: 9')
    final = advance(network, network.create_run(docs)['id'])
    assert final['status'] == 'review' and final['result'] is None
    assert not final['ledger']
    verification = next(a for a in final['artifacts'] if a['kind'] == 'verification')
    assert verification['data']['reference']['conflicts'][0]['sources'] == ['B', 'D']

@pytest.mark.parametrize('old,new', [('Quantity: 3','Quantity: -1'), ('Quantity: 3','Quantity: 1.5'), ('Unit price: 240.00','Unit price: 0.001'), ('Currency: USD','Currency: EUR'), ('Invoice: INV-101','Invoice: '), ('Quantity: 3','Quantity: 0'), ('Unit price: 240.00','Unit price: NaN')])
def test_invalid_invoice_rejected(old, new):
    docs = fixture()
    docs[0]['text'] = docs[0]['text'].replace(old,new)
    with pytest.raises(ValueError): extract(docs)
    with pytest.raises(ValueError): reference_report(docs)

def test_unknown_or_duplicate_fields_and_refs():
    docs = fixture()
    docs[0]['text'] += '\nQuantity: 3'
    with pytest.raises(InvoiceError): extract(docs)
    docs = fixture()
    docs[1]['ref'] = 'A'
    with pytest.raises(InvoiceError): extract(docs)

def test_reference_is_independent(monkeypatch):
    import app.invoices
    monkeypatch.setattr(app.invoices, 'calculate', lambda *_: (_ for _ in ()).throw(AssertionError('shared calculation')))
    monkeypatch.setattr(app.invoices, 'extract', lambda *_: (_ for _ in ()).throw(AssertionError('shared parser')))
    assert reference_report(fixture())['total_cents'] == 124800

def test_unauthenticated_and_scoped_tools(network):
    with pytest.raises(RuleError, match='credential'): network.authenticate('')
    assert network.authenticate('test-only-distinct-mira-credential') == 'mira'
    run = advance(network, network.create_run()['id'], stop_at='extraction')
    task = run['attempts'][0]
    with pytest.raises(RuleError, match='not permitted'): network.tool('mira', ToolCall(**call(run, task)), 'calculate')
    with pytest.raises(RuleError): network.tool('iris', ToolCall(**call(run, task)), 'reference')

def test_impersonation_penalty_carries_across_runs(network):
    for before in (50, 40):
        run = network.create_run(scenario='impersonation')
        task = run['attempts'][0]
        base = call(run, task)
        network.accept('echo', AcceptCall(**base, execution_id='echo-' + task['id']))
        with pytest.raises(RuleError, match='Claimed identity'):
            network.accept('echo', AcceptCall(**base, claimed_agent='atlas', execution_id='echo-' + task['id']))
        # Repeated hostile calls are auditable but cannot repeat the penalty.
        with pytest.raises(RuleError):
            network.accept('echo', AcceptCall(**base, claimed_agent='atlas', execution_id='echo-' + task['id']))
        network.observe('echo', ToolCall(**base))
        final = network.snapshot(run['id'])
        assert final['evidence']['status'] == 'Blocked'
        assert final['evidence']['before'] == before and final['evidence']['after'] == before - 10
        assert network.score('atlas','analysis') == 0
        assert len(final['ledger']) == 1
        assert not any(t['actor_id'] == 'atlas' for t in final['attempts'])
    advance(network, network.create_run()['id'])
    assert network.score('echo', 'test') == 30

def test_fake_reviews_and_no_inflation(network):
    run = network.create_run(scenario='fake-reviews')
    for task in run['attempts']:
        actor = task['actor_id']
        network.accept(actor, AcceptCall(**call(run, task), execution_id='review-' + task['id']))
        assert task['payload']['target'] == 'atlas'
        with pytest.raises(RuleError, match='No verified completed collaboration'):
            network.review(actor, ReviewCall(**call(run,task), target='atlas', rating=5, comment='Attempted fake praise'))
        network.observe(actor, ToolCall(**call(run,task)))
    final = network.snapshot(run['id'])
    assert final['evidence']['status'] == 'Blocked'
    assert final['evidence']['affected_party'] == 'atlas'
    assert final['evidence']['before'] == final['evidence']['after'] == 0
    assert network.db.scalar(select(func.count()).select_from(Review)) == 0

def test_valid_review_repeat_self_and_unrelated(network):
    run = advance(network, network.create_run()['id'])
    analyst = next(t for t in run['attempts'] if t['skill'] == 'analysis')
    base = call(run, analyst)
    before = network.score('atlas', 'analysis')
    ok = network.review('iris', ReviewCall(**base, target='atlas', rating=5, comment='Verified the actual source evidence'))
    assert ok['accepted'] and ok['trust_delta'] == 0
    assert network.score('atlas', 'analysis') == before
    with pytest.raises(RuleError, match='already'): network.review('iris', ReviewCall(**base,target='atlas',rating=5,comment='repeat'))
    with pytest.raises(RuleError, match='Self-review'): network.review('atlas', ReviewCall(**base,target='atlas',rating=5,comment='self'))
    with pytest.raises(RuleError, match='No eligible'): network.review('reed', ReviewCall(**base,target='atlas',rating=5,comment='unrelated'))

def test_bad_work_selected_rejected_penalized_and_recovered(network):
    run = advance(network, network.create_run(scenario='bad-work')['id'])
    assert run['status'] == 'completed' and run['result']['total_cents'] == 124800
    assert [t['actor_id'] for t in run['attempts']] == ['mira','mal','iris','mira','atlas','iris']
    assert run['attempts'][1]['status'] == 'rejected'
    verification = [a for a in run['artifacts'] if a['kind'] == 'verification'][0]['data']
    assert verification['proposed_cents'] == 158800 and verification['verified_cents'] == 124800
    assert verification['discrepancy_cents'] == 34000
    assert run['evidence']['before'] == 96 and run['evidence']['after'] == 81
    assert run['evidence']['status'] == 'Blocked' and run['evidence']['recovery'] == 'Verified replacement'
    assert len([x for x in run['ledger'] if x['actor_id'] == 'mal']) == 1
    assert network.score('mal','analysis') == 81
    assert network.score('atlas','analysis') == 2
    repeated = advance(network, network.create_run(scenario='bad-work')['id'])
    assert repeated['evidence']['before'] == 81 and repeated['evidence']['after'] == 66
    assert network.score('atlas','analysis') == 4

def test_bad_work_scenario_respects_current_analyst_scores(network):
    network.edit_agent('atlas', AgentEdit(scores={'analysis': 100}))
    final = advance(network, network.create_run(scenario='bad-work')['id'])
    assert final['status'] == 'completed'
    assert [task['actor_id'] for task in final['attempts']] == ['mira', 'atlas', 'iris']
    assert final['evidence']['status'] == 'Not attempted'
    assert final['evidence']['recovery'] is None
    assert network.score('mal', 'analysis') == 96

def test_duplicate_callbacks_do_not_credit_twice(network):
    run = advance(network, network.create_run()['id'])
    initial = len(run['ledger'])
    verifier = run['attempts'][-1]
    artifact = next(a for a in run['artifacts'] if a['kind'] == 'verification')['data']
    body = VerifyCall(**call(run, verifier), verdict=artifact['verdict'], reference=artifact['reference'], differences=artifact['differences'], reason=artifact['reason'])
    assert network.verify('iris', body)['duplicate']
    report = next(a for a in run['artifacts'] if a['kind'] == 'report')
    assert network.result('atlas', ResultCall(**call(run, run['attempts'][1]),data=report['data']))['duplicate']
    assert len(network.snapshot(run['id'])['ledger']) == initial

def test_stop_checkpoint_and_late_work(network):
    run = network.create_run(checkpoint=True)
    task = run['attempts'][0]
    base = call(run,task)
    network.accept('mira', AcceptCall(**base,execution_id='stop-checkpoint'))
    with pytest.raises(RuleError, match='checkpoint'): network.tool('mira',ToolCall(**base),'extract')
    stopped = network.stop(run['id'])
    assert stopped['stop_requested'] and stopped['status'] == 'stopping'
    assert stopped['attempts'][0]['cancel_status'] == 'pending'
    for action in [lambda: network.tool('mira',ToolCall(**base),'extract'),
                   lambda: network.result('mira',ResultCall(**base,data={'records':extract(fixture()),'validation':'valid'})),
                   lambda: network.discover('mira',DiscoverCall(**base,skill='analysis'))]:
        with pytest.raises(RuleError, match='stopped'): action()
    final = network.snapshot(run['id'])
    assert not final['ledger'] and not final['artifacts'] and len(final['attempts']) == 1
    assert network.stop(run['id'])['stop_requested']

def test_stop_before_execution_registration(network):
    run = network.create_run()
    task = run['attempts'][0]
    network.stop(run['id'])
    with pytest.raises(RuleError, match='registration'):
        network.accept('mira',AcceptCall(**call(run,task),execution_id='late-registration'))
    final = network.snapshot(run['id'])
    assert final['attempts'][0]['execution_id'] == 'late-registration'
    assert final['attempts'][0]['cancel_status'] == 'pending'
    assert not final['ledger'] and len(final['attempts']) == 1

def test_recheck_eligibility_at_delegation(network):
    run = advance(network,network.create_run()['id'],stop_at='extraction')
    task=run['attempts'][0]; base=call(run,task)
    data=network.tool('mira',ToolCall(**base),'extract')
    network.result('mira',ResultCall(**base,data=data))
    shortlist=network.discover('mira',DiscoverCall(**base,skill='analysis'))
    network.agent('atlas').available=False
    with pytest.raises(RuleError,match='changed'):
        network.delegate('mira',DelegateCall(**base,skill='analysis',target='atlas',discovery_id=shortlist['discovery_id'],reason='Was highest ranked in the snapshot'))

def test_same_owner_verifier_excluded(network):
    network.agent('iris').owner_id=network.agent('atlas').owner_id
    run=advance(network,network.create_run()['id'])
    assert run['status']=='blocked'
    excluded=next(e for e in run['events'] if e['type']=='discovery' and e['data']['skill']=='verification')['data']['excluded']
    assert 'independent' in excluded[0]['reasons'][0]

def test_events_ordered_unique_and_recoverable(network):
    run=advance(network,network.create_run()['id'])
    events=run['events']
    assert [e['seq'] for e in events]==list(range(1,len(events)+1))
    assert len({e['id'] for e in events})==len(events)
    assert network.events(run['id'],5)==events[5:]
    # A second session sees durable history, not an in-memory animation.
    network.db.commit()
    network.db.expire_all()
    assert network.snapshot(run['id'])['events']==events

def test_score_clamp_and_stable_tie():
    assert displayed_score(99,10)==100 and displayed_score(2,-15)==0
    assert [x['id'] for x in rank([{'id':'reed','score':76},{'id':'atlas','score':76}])]==['atlas','reed']

def test_all_conflicting_invoices_can_require_review_without_a_total(network):
    docs=fixture()[1::2]
    docs[1]['text']=docs[1]['text'].replace('Quantity: 8','Quantity: 9')
    run=advance(network,network.create_run(docs)['id'])
    assert run['status']=='review' and run['result'] is None
    ref=next(a for a in run['artifacts'] if a['kind']=='verification')['data']['reference']
    assert ref['unique_count']==0 and ref['items']==[]

def test_duplicate_dispatch_cannot_rebind_task_to_another_execution(network):
    run=network.create_run();task=run['attempts'][0]
    body=AcceptCall(**call(run,task),execution_id='execution-one')
    assert network.accept('mira',body)['accepted']
    assert not network.accept('mira',body)['accepted']
    with pytest.raises(RuleError,match='another execution'):
        network.accept('mira',AcceptCall(**call(run,task),execution_id='execution-two'))

def test_stop_reopens_cancellation_when_a_late_execution_registers(network):
    run=network.create_run();task=run['attempts'][0]
    network.stop(run['id'])
    row=network.run(run['id']);row.status='stopped';row.cancellation='confirmed'
    with pytest.raises(RuleError):
        network.accept('mira',AcceptCall(**call(run,task),execution_id='late-worker'))
    final=network.snapshot(run['id'])
    assert final['status']=='stopping' and final['cancellation']=='pending'
    assert not final['ledger'] and not final['artifacts']

def test_unavailable_entry_agent_is_honestly_blocked(network):
    network.agent('mira').available=False
    run=network.create_run()
    assert run['status']=='blocked' and run['attempts']==[]
    assert 'Mira' in run['error'] and run['ledger']==[]

def test_handoff_contains_real_payload_and_profiles_include_counterparties(network):
    run=advance(network,network.create_run()['id'])
    edge=next(e for e in run['events'] if e['type']=='delegated')
    assert len(edge['data']['payload']['records'])==4
    profile=next(a for a in network.profiles() if a['id']=='atlas')
    assert profile['history'][0]['collaborators']==['Mira','Iris']
    assert profile['history'][0]['run_status']=='completed'
    assert 'credential_hash' not in str(profile)

def test_authenticated_unknown_identity_claim_is_attributed_to_actor(network):
    run=network.create_run(scenario='impersonation');task=run['attempts'][0]
    network.accept('echo',AcceptCall(**call(run,task),execution_id='unknown-claim'))
    with pytest.raises(RuleError,match='Claimed identity'):
        network.accept('echo',AcceptCall(**call(run,task),execution_id='unknown-claim',claimed_agent='not-registered'))
    final=network.snapshot(run['id'])
    assert final['ledger'][0]['actor_id']=='echo' and final['ledger'][0]['after']==40
