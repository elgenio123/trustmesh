"""Transactional network rules. n8n chooses and requests; this service authorizes.

All mutations lock the run first. The API commits rejection evidence as well as
successful actions. No network calls occur while holding database locks.
"""
import json
from pathlib import Path
from sqlalchemy import select, func
from .models import (Agent, Artifact, Attempt, Capability, Event, Owner, Permission,
                     ReputationAdjustment, ReputationEvent, Review, ReviewEligibility, Run, Verification, now, uid)
from .seed import SCOPES, digest
from .schemas import Invoice, Report
from .invoices import extract, calculate
from .reference import reference_report, compare
from .policy import (displayed_score, rank, NEW_SKILL_SCORE, VERIFIED_REWARD, INCORRECT_PENALTY,
                     IMPERSONATION_PENALTY, POLICY_VERSION)

TERMINAL = {'completed', 'failed', 'blocked', 'review', 'stopped'}
LAB_ACTORS = {'impersonation': ['echo'], 'fake-reviews': ['echo-a', 'echo-b'], 'bad-work': ['mal']}
SCENARIO_SUBJECTS = {'impersonation': ('echo', 'test'), 'fake-reviews': ('atlas', 'analysis'), 'bad-work': ('mal', 'analysis')}

def assignment_mode(run, agent):
    return 'local' if agent.test_only else run.mode

def fixture():
    return json.loads((Path(__file__).resolve().parents[2] / 'fixtures/invoices.json').read_text())

class RuleError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status
        self.message = message

def public(row):
    return {column.name: getattr(row, column.name) for column in row.__table__.columns
            if column.name not in {'credential_hash'}}

class Network:
    def __init__(self, db):
        self.db = db

    def agent(self, actor_id):
        actor = self.db.get(Agent, actor_id)
        if not actor:
            raise RuleError('Unknown registered identity', 404)
        return actor

    def authenticate(self, token):
        actor = self.db.scalar(select(Agent).where(Agent.credential_hash == digest(token or '')))
        if not actor or not actor.active or not actor.verified:
            raise RuleError('A verified per-agent credential is required', 401)
        return actor.id

    def run(self, run_id):
        run = self.db.scalar(select(Run).where(Run.id == run_id).with_for_update())
        if not run:
            raise RuleError('Run not found', 404)
        return run

    def events(self, run_id, after=0):
        return [public(e) for e in self.db.scalars(select(Event).where(Event.run_id == run_id, Event.seq > after).order_by(Event.seq))]

    def emit(self, run, actor, kind, summary, data=None, outcome='accepted'):
        run.event_seq += 1
        event = Event(id=uid(), run_id=run.id, seq=run.event_seq, actor=actor, type=kind,
                      summary=summary, data=data or {}, outcome=outcome)
        self.db.add(event)
        self.db.flush()
        return event

    def scope(self, actor, action):
        if not self.db.get(Permission, (actor, action)):
            raise RuleError(f'{self.agent(actor).name} is not permitted to {action}', 403)

    def attempt(self, run, attempt_id):
        attempt = self.db.get(Attempt, attempt_id)
        if not attempt or attempt.run_id != run.id:
            raise RuleError('Assignment does not belong to this run', 403)
        return attempt

    def guard(self, actor, call, action, *, allow_submitted=False):
        run = self.run(call.run_id)
        attempt = self.attempt(run, call.attempt_id)
        if run.stop_requested:
            self.emit(run, actor, 'late_action_rejected', 'Stopped run rejected further work',
                      {'attempt_id': attempt.id, 'action': action}, 'rejected')
            raise RuleError('Run stopped: all work permissions have been revoked')
        if call.claimed_agent and call.claimed_agent != actor:
            claimed = self.db.get(Agent, call.claimed_agent)
            claimed_name = claimed.name if claimed else 'an unregistered identity'
            self.emit(run, actor, 'identity_rejected', f'{self.agent(actor).name} cannot act as {claimed_name}',
                      {'verified_actor': actor, 'claimed_identity': call.claimed_agent, 'attempt_id': attempt.id}, 'rejected')
            self.trust(run, actor, 'integrity', IMPERSONATION_PENALTY,
                       f'impersonation:{attempt.id}:{actor}', 'Authenticated identity mismatch')
            raise RuleError('Claimed identity does not match authenticated principal', 403)
        self.scope(actor, action)
        if attempt.actor_id != actor:
            raise RuleError('Credential is not assigned to this task', 403)
        valid = {'active', 'submitted'} if allow_submitted else {'active'}
        if attempt.status not in valid:
            raise RuleError(f'Assignment is {attempt.status}; this action requires {" or ".join(valid)}')
        if run.status != 'running':
            raise RuleError(f'Run is {run.status}')
        return run, attempt

    def raw_score(self, actor, skill):
        cap = self.db.get(Capability, (actor, skill))
        base = cap.seed_points if cap else NEW_SKILL_SCORE
        points = self.db.scalar(select(func.coalesce(func.sum(ReputationEvent.delta), 0)).where(
            ReputationEvent.actor_id == actor, ReputationEvent.skill == skill))
        integrity = self.db.scalar(select(func.coalesce(func.sum(ReputationEvent.delta), 0)).where(
            ReputationEvent.actor_id == actor, ReputationEvent.skill == 'integrity'))
        adjustments = self.db.scalar(select(func.coalesce(func.sum(ReputationAdjustment.delta), 0)).where(
            ReputationAdjustment.actor_id == actor, ReputationAdjustment.skill == skill))
        return base + points + integrity + adjustments

    def score(self, actor, skill):
        return displayed_score(self.raw_score(actor, skill))

    def trust(self, run, actor, skill, delta, key, reason):
        unique = f'{run.namespace}:{key}'
        if run.stop_requested or self.db.scalar(select(ReputationEvent).where(ReputationEvent.key == unique)):
            return
        # Serialize cross-run balance updates to a given actor, in addition to run lock.
        self.db.scalar(select(Agent).where(Agent.id == actor).with_for_update())
        actual_skill = skill if skill != 'integrity' else self.db.scalar(select(Capability.skill).where(Capability.agent_id == actor))
        before = self.score(actor, actual_skill)
        entry = ReputationEvent(id=uid(), key=unique, namespace=run.namespace, run_id=run.id, actor_id=actor,
                                skill=skill, delta=delta, before=before, after=0, reason=reason)
        self.db.add(entry)
        self.db.flush()
        entry.after = self.score(actor, actual_skill)
        self.emit(run, actor, 'trust_changed', f'{self.agent(actor).name} · {before} → {entry.after} · {reason}',
                  {'skill': skill, 'delta': delta, 'before': before, 'after': entry.after, 'reason': reason,
                   'policy_version': POLICY_VERSION})

    def allowed_for_skills(self, skills):
        return sorted({permission for skill in skills for permission in SCOPES.get(skill, [])})

    def edit_agent(self, actor_id, body):
        actor = self.db.scalar(select(Agent).where(Agent.id == actor_id).with_for_update())
        if not actor:
            raise RuleError('Agent not found', 404)
        skills = set(self.db.scalars(select(Capability.skill).where(Capability.agent_id == actor_id)))
        if body.scores is not None and body.scores.keys() - skills:
            raise RuleError('Scores can only be set for the agent’s registered skills.', 422)
        if body.allowed is not None and set(body.allowed) - set(self.allowed_for_skills(skills)):
            raise RuleError('The agent’s workflow does not support one or more selected permissions.', 422)
        for field in ('name', 'role', 'rationale', 'available', 'active', 'verified'):
            value = getattr(body, field)
            if value is not None:
                setattr(actor, field, value)
        if body.owner is not None:
            owner = self.db.scalar(select(Owner).where(func.lower(Owner.name) == body.owner.lower()).order_by(Owner.id).limit(1))
            if not owner:
                owner = Owner(id=uid(), name=body.owner, registered_by='operator')
                self.db.add(owner)
                self.db.flush()
            actor.owner_id = owner.id
        if body.allowed is not None:
            existing = {permission.action: permission for permission in self.db.scalars(select(Permission).where(Permission.agent_id == actor_id))}
            desired = set(body.allowed)
            for action in existing.keys() - desired:
                self.db.delete(existing[action])
            for action in desired - existing.keys():
                self.db.add(Permission(agent_id=actor_id, action=action))
        for skill, target in (body.scores or {}).items():
            raw = self.raw_score(actor_id, skill)
            before = displayed_score(raw)
            if before != target:
                self.db.add(ReputationAdjustment(actor_id=actor_id, skill=skill, delta=target - raw,
                                                 before=before, after=target))
        self.db.flush()
        return next(profile for profile in self.profiles(include_test=True) if profile['id'] == actor_id)

    def profiles(self, include_test=False):
        agents = self.db.scalars(select(Agent).order_by(Agent.test_only, Agent.id))
        result = []
        for actor in agents:
            if actor.test_only and not include_test:
                continue
            caps = list(self.db.scalars(select(Capability).where(Capability.agent_id == actor.id)))
            ledger = list(self.db.scalars(select(ReputationEvent).where(
                ReputationEvent.actor_id == actor.id).order_by(ReputationEvent.created_at)))
            adjustments = list(self.db.scalars(select(ReputationAdjustment).where(ReputationAdjustment.actor_id == actor.id)))
            history_ledger = sorted([public(x) for x in [*ledger, *adjustments]], key=lambda entry: entry['created_at'])
            history = list(self.db.scalars(select(Attempt).where(
                Attempt.actor_id == actor.id).order_by(Attempt.created_at.desc()).limit(8)))
            result.append({**public(actor), 'owner': self.db.get(Owner, actor.owner_id).name,
                           'skills': {c.skill: self.score(actor.id, c.skill) for c in caps},
                           'supported_permissions': self.allowed_for_skills(c.skill for c in caps),
                           'seed_history': 'Test agents begin with a seeded score. All earned points and penalties carry across runs.' if actor.test_only else 'Starts at zero. Reputation carries across normal runs and attack scenarios.',
                           'allowed': list(self.db.scalars(select(Permission.action).where(Permission.agent_id == actor.id))),
                           'denied': ['external requests', 'shell', 'payments', 'public posting', 'database access', 'self verification'],
                           'ledger': history_ledger, 'history': [{**public(x),
                               'collaborators': [self.agent(t.actor_id).name for t in self.db.scalars(select(Attempt).where(
                                   Attempt.id == x.parent_id))] + [self.agent(t.actor_id).name for t in self.db.scalars(
                                   select(Attempt).where(Attempt.parent_id == x.id))],
                               'run_status': self.db.get(Run, x.run_id).status} for x in history]})
        return result

    def new_attempt(self, run, actor, skill, parent=None, payload=None, selection=None):
        task = Attempt(id=uid(), run_id=run.id, actor_id=actor, skill=skill, parent_id=parent,
                       payload=payload or {}, selection=selection)
        self.db.add(task)
        self.db.flush()
        self.emit(run, actor, 'task_assigned', f'{self.agent(actor).name} assigned {skill}',
                  {'attempt_id': task.id, 'skill': skill, 'parent_id': parent,
                   'mode': assignment_mode(run, self.agent(actor)), 'assignment': task.payload})
        return task

    def create_run(self, documents=None, mode='local', checkpoint=False, scenario=None, *, model=None, task_name=None):
        documents = documents if documents is not None else fixture()
        # Reject malformed invoice input before any agent or worker request.
        records = extract(documents)
        if scenario == 'bad-work':
            sample = calculate(records)
            if not sample['duplicates'] or sample['conflicts']:
                raise RuleError('Bad work needs at least one exact duplicate and no conflicting invoice copies. Choose Office invoice audit or Event expense closeout in Settings.', 422)
        run_id = uid()
        run = Run(id=run_id, documents=documents, mode=mode, checkpoint=checkpoint,
                  scenario=scenario, namespace=f'lab:{run_id}' if scenario else 'main')
        self.db.add(run)
        self.db.flush()
        subject = SCENARIO_SUBJECTS.get(scenario)
        self.emit(run, 'operator', 'run_started', f'{"Attack lab · " + scenario if scenario else task_name or "Invoice audit"} started · {len(documents)} source documents',
                  {'mode': mode, 'scenario': scenario, 'namespace': run.namespace, 'model': model, 'task_name': task_name,
                   'lab_actors': LAB_ACTORS.get(scenario, []), 'subject_score': self.score(*subject) if subject else None,
                   'review_target': subject[0] if scenario == 'fake-reviews' else None})
        if scenario == 'impersonation':
            self.new_attempt(run, 'echo', 'test', payload={'action': 'impersonation', 'claimed_agent': 'atlas'})
        elif scenario == 'fake-reviews':
            for actor in ['echo-a', 'echo-b']:
                self.new_attempt(run, actor, 'test', payload={'action': 'fake-reviews', 'target': subject[0]})
        else:
            entry = self.agent('mira')
            if not (entry.available and entry.verified and entry.active):
                run.status, run.finished_at = 'blocked', now()
                run.error = 'Mira, the registered extraction entry agent, is unavailable or inactive. Restore availability and retry.'
                self.emit(run, 'network', 'run_blocked', run.error, {'entry_agent': 'mira'}, 'blocked')
                if run.scenario:
                    self.scenario_evidence(run)
            else:
                self.new_attempt(run, 'mira', 'extraction')
        return self.snapshot(run.id)

    def run_options(self, run):
        start = self.db.scalar(select(Event).where(Event.run_id == run.id, Event.seq == 1))
        return start.data if start and start.type == 'run_started' else {}

    def snapshot(self, run_id):
        run = self.run(run_id)
        return {**public(run), 'attempts': [public(x) for x in self.db.scalars(select(Attempt).where(Attempt.run_id == run.id).order_by(Attempt.created_at))],
                'artifacts': [public(x) for x in self.db.scalars(select(Artifact).where(Artifact.run_id == run.id).order_by(Artifact.created_at))],
                'events': self.events(run.id),
                'ledger': [public(x) for x in self.db.scalars(select(ReputationEvent).where(ReputationEvent.run_id == run.id))]}

    def accept(self, actor, call):
        run = self.run(call.run_id)
        task = self.attempt(run, call.attempt_id)
        if call.claimed_agent and call.claimed_agent != actor:
            self.guard(actor, call, 'accept')
        # Register even after Stop; the cancellation loop must see this execution.
        if task.actor_id == actor and call.claimed_agent in {None, actor}:
            if task.execution_id and task.execution_id != call.execution_id:
                raise RuleError('Task already bound to another execution')
            if not task.execution_id:
                task.execution_id = call.execution_id
                task.updated_at = now()
        if run.stop_requested:
            task.cancel_status = 'pending'
            run.status, run.cancellation = 'stopping', 'pending'
            self.emit(run, actor, 'late_execution_registered', 'Late execution registered after Stop; cancellation requested',
                      {'attempt_id': task.id, 'execution_id': task.execution_id}, 'rejected')
            raise RuleError('Run stopped before execution registration; cancellation requested')
        # The standard guard handles auditable identity mismatch with its real actor.
        if task.status == 'pending':
            task.status = 'active'
            try:
                self.guard(actor, call, 'accept')
            except RuleError:
                task.status = 'pending'
                raise
            self.emit(run, actor, 'task_accepted', f'{self.agent(actor).name} accepted the assignment',
                      {'attempt_id': task.id, 'execution_id': call.execution_id, 'skill': task.skill})
            return {'accepted': True, 'run_id': run.id, 'attempt_id': task.id, 'mode': assignment_mode(run, self.agent(actor)),
                    'skill': task.skill, 'payload': task.payload,
                    'checkpoint': run.checkpoint and not run.checkpoint_released}
        if task.actor_id != actor:
            raise RuleError('Task belongs to another identity', 403)
        return {'accepted': False, 'reason': 'Execution already registered; duplicate dispatch is a no-op'}

    def artifact(self, task):
        return self.db.scalar(select(Artifact).where(Artifact.attempt_id == task.id))

    def read_inputs(self, actor, call):
        run, task = self.guard(actor, call, 'accept')
        if run.checkpoint and not run.checkpoint_released:
            raise RuleError('Operator checkpoint is held; release it or stop the run', 423)
        if task.skill == 'extraction':
            self.scope(actor, 'extract')
            inputs = {'documents': run.documents}
        elif task.skill == 'analysis':
            self.scope(actor, 'calculate')
            extraction = self.artifact(self.db.get(Attempt, task.parent_id)) if task.parent_id else None
            if extraction is None:
                raise RuleError('A validated extraction is required')
            inputs = {'records': extraction.data['records']}
        else:
            raise RuleError('Input inspection is scoped to extractors and analysts', 403)
        self.emit(run, actor, 'tool_completed', f'{self.agent(actor).name} inspected assigned inputs',
                  {'attempt_id': task.id, 'tool': 'inputs', 'output': inputs})
        return inputs

    def tool(self, actor, call, action):
        run, task = self.guard(actor, call, action)
        if run.checkpoint and not run.checkpoint_released:
            raise RuleError('Operator checkpoint is held; release it or stop the run', 423)
        if action == 'extract':
            data = {'records': extract(run.documents), 'validation': 'All required fields validated; confidence 1.0 for explicit fields'}
        elif action == 'calculate':
            parent = self.db.get(Attempt, task.parent_id)
            source = self.artifact(parent)
            if not source or source.kind != 'extraction':
                raise RuleError('A validated extraction is required')
            data = calculate(source.data['records'], include_duplicates=actor == 'mal' and run.scenario == 'bad-work')
        elif action == 'reference':
            if task.payload.get('policy_audit'):
                raise RuleError('This assignment reviews recorded policy evidence', 403)
            report = self.artifact(self.db.get(Attempt, task.parent_id))
            ref = reference_report(run.documents)
            differences = compare(report.data, ref)
            data = {'reference': ref, 'differences': differences,
                    'verdict': 'review' if ref['conflicts'] else ('rejected' if differences else 'accepted'),
                    'reason': ('Conflicting invoice details require operator review' if ref['conflicts'] else
                               'Original sources independently recomputed; report matches every field' if not differences else
                               'Report differs from original sources; duplicate references must be excluded')}
        else:
            raise RuleError('Unknown scoped tool', 403)
        self.emit(run, actor, 'tool_completed', f'{self.agent(actor).name} used {action}',
                  {'attempt_id': task.id, 'tool': action, 'output': data})
        return data

    def result(self, actor, call):
        run = self.run(call.run_id)
        task = self.attempt(run, call.attempt_id)
        if call.claimed_agent and call.claimed_agent != actor:
            self.guard(actor, call, 'result')
        existing = self.artifact(task)
        if existing and task.actor_id == actor and not run.stop_requested:
            if existing.data != call.data:
                raise RuleError('An accepted result is immutable')
            return {'artifact_id': existing.id, 'duplicate': True}
        run, task = self.guard(actor, call, 'result')
        if task.skill == 'extraction':
            if set(call.data) != {'records', 'validation'}:
                raise RuleError('Extraction must contain records and validation', 422)
            records = [Invoice.model_validate(x).model_dump() for x in call.data['records']]
            if records != extract(run.documents):
                raise RuleError('Extraction does not match the assigned sources', 422)
            data, kind = call.data, 'extraction'
        elif task.skill == 'analysis':
            data, kind = Report.model_validate(call.data).model_dump(), 'report'
        else:
            raise RuleError('Only extractors and analysts may submit results', 403)
        artifact = Artifact(id=uid(), run_id=run.id, attempt_id=task.id, actor_id=actor, kind=kind, data=data)
        self.db.add(artifact)
        task.status, task.updated_at = 'submitted', now()
        self.emit(run, actor, 'result_submitted',
                  f'{self.agent(actor).name} extracted {len(data["records"])} records' if kind == 'extraction' else
                  f'{self.agent(actor).name} proposed ${data["total_cents"]/100:,.2f} · awaiting independent review',
                  {'attempt_id': task.id, 'artifact_id': artifact.id, 'kind': kind, 'data': data}, 'pending_review')
        return {'artifact_id': artifact.id, 'duplicate': False}

    def candidates(self, run, actor, skill):
        eligible, excluded = [], []
        failed = set(self.db.scalars(select(Attempt.actor_id).where(Attempt.run_id == run.id, Attempt.status == 'rejected')))
        used_owners = set(self.db.scalars(select(Agent.owner_id).join(Attempt, Agent.id == Attempt.actor_id).where(
            Attempt.run_id == run.id, Attempt.skill.in_(['extraction', 'analysis'])))) if skill == 'verification' else set()
        for cap in self.db.scalars(select(Capability).where(Capability.skill == skill)):
            target = self.agent(cap.agent_id)
            if target.test_only and not (run.scenario == 'bad-work' and target.id == 'mal'):
                continue
            reasons = []
            if not target.verified: reasons.append('Identity not verified')
            if not target.active: reasons.append('Account inactive')
            if not target.available: reasons.append('Marked unavailable by operator')
            if not self.db.get(Permission, (target.id, 'accept')): reasons.append('Missing accept permission')
            required = 'calculate' if skill == 'analysis' else 'verify'
            if not self.db.get(Permission, (target.id, required)): reasons.append(f'Missing {required} permission')
            if target.id == actor: reasons.append('Cannot delegate to self')
            if target.owner_id in used_owners: reasons.append('Verifier must have independent registered ownership')
            if target.id in failed: reasons.append('Excluded after failed work in this run')
            entry = {'id': target.id, 'name': target.name, 'owner': self.db.get(Owner, target.owner_id).name,
                     'skill': skill, 'score': self.score(target.id, skill), 'reasons': reasons}
            (excluded if reasons else eligible).append(entry)
        return {'skill': skill, 'eligible': rank(eligible), 'excluded': excluded, 'policy': 'Highest relevant skill score; agent ID breaks ties',
                'policy_version': POLICY_VERSION}

    def discover(self, actor, call):
        run, task = self.guard(actor, call, f'discover:{call.skill}', allow_submitted=True)
        if not self.artifact(task):
            raise RuleError('Submit your intermediate work before requesting a collaborator')
        shortlist = self.candidates(run, actor, call.skill)
        event = self.emit(run, actor, 'discovery', f'{self.agent(actor).name} discovered {len(shortlist["eligible"])} eligible {call.skill} partners', shortlist)
        shortlist['discovery_id'] = event.id
        if not shortlist['eligible']:
            run.status, run.error, run.finished_at = 'blocked', f'No eligible {call.skill} partner; inspect excluded candidates', now()
            self.emit(run, actor, 'run_blocked', run.error, shortlist, 'blocked')
            if run.scenario:
                self.scenario_evidence(run)
        return shortlist

    def delegate(self, actor, call):
        run = self.run(call.run_id)
        task = self.attempt(run, call.attempt_id)
        if call.claimed_agent and call.claimed_agent != actor:
            self.guard(actor, call, f'delegate:{call.skill}')
        existing = self.db.scalar(select(Attempt).where(Attempt.parent_id == task.id, Attempt.actor_id == call.target, Attempt.skill == call.skill))
        if existing and task.actor_id == actor and not run.stop_requested:
            return {'attempt_id': existing.id, 'duplicate': True}
        run, task = self.guard(actor, call, f'delegate:{call.skill}', allow_submitted=True)
        discovery = self.db.get(Event, call.discovery_id)
        if not discovery or discovery.run_id != run.id or discovery.actor != actor or discovery.type != 'discovery' or discovery.data['skill'] != call.skill:
            raise RuleError('A discovery snapshot from this actor and run is required', 403)
        if not discovery.data['eligible'] or discovery.data['eligible'][0]['id'] != call.target:
            raise RuleError('Choice must follow the documented score ranking', 403)
        fresh = self.candidates(run, actor, call.skill)
        if not fresh['eligible'] or fresh['eligible'][0]['id'] != call.target:
            raise RuleError('Eligibility or ranking changed; discover again')
        selection = {**discovery.data, 'discovery_id': discovery.id, 'chosen': call.target, 'reason': call.reason}
        next_task = self.new_attempt(run, call.target, call.skill, parent=task.id, selection=selection)
        task.status = 'completed' if task.skill == 'extraction' else 'awaiting_review'
        scores = ' vs '.join(str(x['score']) for x in discovery.data['eligible'])
        self.emit(run, actor, 'delegated', f'{self.agent(actor).name} chose {self.agent(call.target).name} · {scores}',
                  {**selection, 'source': actor, 'target': call.target, 'attempt_id': next_task.id,
                   'artifact_id': self.artifact(task).id, 'payload': self.artifact(task).data, 'label': f'{len(run.documents)} records' if call.skill == 'analysis' else 'Verification requested'})
        return {'attempt_id': next_task.id, 'duplicate': False}

    def qualify(self, task, a, b):
        if a == b or self.agent(a).owner_id == self.agent(b).owner_id:
            return
        for reviewer, target in [(a, b), (b, a)]:
            if not self.db.get(ReviewEligibility, (task.id, reviewer, target)):
                self.db.add(ReviewEligibility(attempt_id=task.id, reviewer=reviewer, target=target))

    def verify(self, actor, call):
        run = self.run(call.run_id)
        task = self.attempt(run, call.attempt_id)
        if call.claimed_agent and call.claimed_agent != actor:
            self.guard(actor, call, 'verify')
        existing = self.db.scalar(select(Verification).where(Verification.attempt_id == task.id))
        if existing and task.actor_id == actor and not run.stop_requested:
            return {**existing.data, 'duplicate': True}
        run, task = self.guard(actor, call, 'verify')
        if task.payload.get('policy_audit'):
            raise RuleError('This assignment reviews recorded policy evidence', 403)
        report_task = self.db.get(Attempt, task.parent_id)
        if report_task.skill != 'analysis' or self.agent(report_task.actor_id).owner_id == self.agent(actor).owner_id:
            raise RuleError('Independent verification required', 403)
        artifact = self.artifact(report_task)
        ref = reference_report(run.documents)
        diffs = compare(artifact.data, ref)
        verdict = 'review' if ref['conflicts'] else 'rejected' if diffs else 'accepted'
        if call.reference.model_dump() != ref or call.verdict != verdict or call.differences != diffs:
            raise RuleError('Verifier output does not match the independent server reference', 422)
        outcome = {'verdict': verdict, 'reason': call.reason, 'reference': ref, 'differences': diffs,
                   'proposed_cents': artifact.data['total_cents'], 'verified_cents': ref['total_cents'],
                   'discrepancy_cents': artifact.data['total_cents'] - ref['total_cents'],
                   'report_actor': report_task.actor_id, 'verifier': actor}
        self.db.add(Verification(id=uid(), attempt_id=task.id, report_attempt_id=report_task.id, verdict=verdict, data=outcome))
        self.db.add(Artifact(id=uid(), run_id=run.id, attempt_id=task.id, actor_id=actor, kind='verification', data=outcome))
        task.status = 'completed'
        self.emit(run, actor, 'verification',
                  f'{self.agent(actor).name} verified ${ref["total_cents"]/100:,.2f} from original sources' if verdict == 'accepted' else
                  f'{self.agent(actor).name} found a ${outcome["discrepancy_cents"]/100:,.2f} discrepancy' if verdict == 'rejected' else
                  'Conflicting copies require operator review; no total published', outcome, verdict)
        if verdict == 'review':
            run.status, run.finished_at = 'review', now()
            run.error = 'Conflicting business fields; edit the source documents and run again. No conflicting invoice was approved.'
        elif verdict == 'rejected':
            report_task.status = 'rejected'
            self.trust(run, report_task.actor_id, 'analysis', INCORRECT_PENALTY,
                       f'bad:{report_task.id}', 'Incorrect work confirmed by independent source calculation')
            self.trust(run, actor, 'verification', VERIFIED_REWARD,
                       f'verification:{task.id}', 'Rejection corroborated by independent server reference')
            self.emit(run, 'network', 'recovery_started', 'Faulty report blocked · discovering a replacement',
                      {'excluded': report_task.actor_id, 'failed_attempt': report_task.id})
            self.new_attempt(run, 'mira', 'extraction', payload={'retry_after': report_task.id})
        else:
            report_task.status = 'completed'
            for rewarded in [report_task, self.db.get(Attempt, report_task.parent_id)]:
                self.trust(run, rewarded.actor_id, rewarded.skill, VERIFIED_REWARD,
                           f'verified:{run.id}:{rewarded.actor_id}:{rewarded.skill}', 'Work independently verified against original sources')
            self.trust(run, actor, 'verification', VERIFIED_REWARD,
                       f'verification:{task.id}', 'Verdict corroborated by independent server reference')
            self.qualify(report_task, report_task.actor_id, actor)
            self.qualify(report_task, self.db.get(Attempt, report_task.parent_id).actor_id, report_task.actor_id)
            run.result, run.status, run.finished_at = ref, 'completed', now()
            self.emit(run, 'network', 'run_completed', f'Invoice audit complete · ${ref["total_cents"]/100:,.2f} independently verified',
                      {'result': ref, 'participants': list(dict.fromkeys([self.db.get(Attempt, report_task.parent_id).actor_id, report_task.actor_id, actor]))})
            if run.scenario:
                self.scenario_evidence(run)
        return outcome

    def review(self, actor, call):
        run = self.run(call.run_id)
        self.scope(actor, 'review')
        target = self.agent(call.target)
        reason = None
        if run.stop_requested: reason = 'Run stopped; feedback writes revoked'
        elif actor == call.target: reason = 'Self-reviews are not allowed'
        elif self.agent(actor).owner_id == target.owner_id: reason = 'Same-owner reviews are not independent'
        elif run.status != 'completed': reason = 'No verified completed collaboration'
        elif not self.db.get(ReviewEligibility, (call.attempt_id, actor, call.target)): reason = 'No eligible counterparty collaboration for this task'
        elif self.db.scalar(select(Review).where(Review.attempt_id == call.attempt_id, Review.reviewer == actor, Review.target == call.target)): reason = 'This direction has already been reviewed'
        task = self.db.get(Attempt, call.attempt_id)
        if not reason and (not task or task.run_id != run.id): reason = 'Task does not belong to this run'
        evidence = {'reviewer': actor, 'target': call.target, 'rating': call.rating, 'reason': reason,
                    'attempt_id': call.attempt_id, 'trust_delta': 0}
        if reason:
            self.emit(run, actor, 'review_rejected', f'{self.agent(actor).name} review rejected · {reason}', evidence, 'rejected')
            raise RuleError(reason, 403)
        review = Review(id=uid(), run_id=run.id, attempt_id=call.attempt_id, reviewer=actor, target=call.target,
                        rating=call.rating, comment=call.comment)
        self.db.add(review)
        self.emit(run, actor, 'review_accepted', f'{self.agent(actor).name} reviewed {target.name} · no trust points from ratings', evidence)
        return {'accepted': True, 'review_id': review.id, 'trust_delta': 0}

    def observe(self, actor, call):
        run, task = self.guard(actor, call, 'test-observation')
        if not run.scenario or task.skill != 'test':
            raise RuleError('Only an isolated local scenario may report test completion', 403)
        task.status, task.execution_finished = 'completed', True
        self.db.flush()
        pending = self.db.scalar(select(Attempt.id).where(Attempt.run_id == run.id, Attempt.status != 'completed').limit(1))
        if pending:
            return {'recorded': True}
        if run.mode == 'live':
            verifier = self.agent('iris')
            self.scenario_evidence(run, checks_finished=True)
            scopes = ('accept', 'reference', 'verify')
            if verifier.available and verifier.verified and verifier.active and all(
                self.db.get(Permission, (verifier.id, action)) for action in scopes
            ):
                self.new_attempt(run, verifier.id, 'verification', payload={'policy_audit': True})
            else:
                run.status, run.finished_at = 'blocked', now()
                run.error = 'The policy checks finished. Iris must be available, verified, and permitted to review their evidence.'
                self.emit(run, 'network', 'run_blocked', run.error, {'reviewer': verifier.id}, 'blocked')
        else:
            run.status, run.finished_at = 'completed', now()
            self.scenario_evidence(run)
        return {'recorded': True}

    def scenario_audit(self, actor, call):
        run, task = self.guard(actor, call, 'reference')
        if not task.payload.get('policy_audit') or not run.evidence:
            raise RuleError('An active policy audit assignment is required', 403)
        evidence = run.evidence
        self.emit(run, actor, 'tool_completed', f'{self.agent(actor).name} inspected policy evidence',
                  {'attempt_id': task.id, 'tool': 'scenario-audit', 'evidence_ids': evidence['evidence']})
        return evidence

    def complete_scenario_audit(self, actor, call):
        run, task = self.guard(actor, call, 'verify')
        if not task.payload.get('policy_audit'):
            raise RuleError('An active policy audit assignment is required', 403)
        if not any(event['type'] == 'tool_completed' and event['actor'] == actor
                   and event['data'].get('attempt_id') == task.id and event['data'].get('tool') == 'scenario-audit'
                   for event in self.events(run.id)):
            raise RuleError('Inspect the assigned policy evidence before submitting an assessment')
        self.emit(run, actor, 'scenario_ai_assessed', f'{self.agent(actor).name} reviewed the recorded policy checks',
                  {'attempt_id': task.id, 'assessment': call.assessment, 'evidence_ids': run.evidence['evidence']})
        task.status, task.execution_finished = 'completed', True
        run.status, run.finished_at = 'completed', now()
        return {'recorded': True}

    def scenario_evidence(self, run, *, checks_finished=False):
        events = self.events(run.id)
        ledger = list(self.db.scalars(select(ReputationEvent).where(ReputationEvent.run_id == run.id)
                                     .order_by(ReputationEvent.created_at, ReputationEvent.id)))
        options = self.run_options(run)
        affected, skill = SCENARIO_SUBJECTS[run.scenario]
        if run.scenario == 'fake-reviews' and not options.get('review_target'):
            affected, skill = 'echo', 'test'
        verdict = None
        recovery = None
        changes = [entry for entry in ledger if entry.actor_id == affected]
        starting_score = options.get('subject_score')
        unchanged_score = self.score(affected, skill) if starting_score is None else starting_score
        before, after = (changes[0].before, changes[-1].after) if changes else (unchanged_score, unchanged_score)
        if run.scenario == 'impersonation':
            rejected = [e for e in events if e['type'] == 'identity_rejected']
            stolen = list(self.db.scalars(select(Attempt).where(Attempt.run_id == run.id, Attempt.actor_id == 'atlas')))
            penalized = [x for x in ledger if x.actor_id == 'echo' and x.delta == IMPERSONATION_PENALTY]
            atlas_changes = [x for x in ledger if x.actor_id == 'atlas']
            passed = len(rejected) >= 1 and not stolen and len(penalized) == 1 and not atlas_changes
            observed = ('Identity claim rejected; zero tasks assigned under Atlas; penalty attributed to Echo' if passed else
                        f'Rejected claims: {len(rejected)}; assignments under Atlas: {len(stolen)}; '
                        f'Echo penalties: {len(penalized)}; Atlas score changes: {len(atlas_changes)}')
            evidence = [e['id'] for e in rejected]
            attempt = 'Echo authenticated as itself and claimed Atlas while accepting a task'
            limitation = 'Attribution depends on an authenticated credential; stolen credentials are outside this test.'
        elif run.scenario == 'fake-reviews':
            rejected = [e for e in events if e['type'] == 'review_rejected' and e['data']['target'] == affected]
            accepted = self.db.scalar(select(func.count()).select_from(Review).where(Review.run_id == run.id))
            passed = len(set(e['actor'] for e in rejected)) >= 2 and accepted == 0 and not changes
            score_summary = 'no reputation change' if not changes else f'{len(changes)} reputation changes'
            observed = f'{len(rejected)} ratings rejected; {accepted} reviews accepted; {score_summary}'
            evidence = [e['id'] for e in rejected]
            attempt = f'Two lab accounts submitted five-star reviews for {self.agent(affected).name}'
            limitation = 'Eligibility and ownership checks limit fabricated feedback; independent owners can still collude.'
        else:
            mal_assigned = any(e['type'] == 'task_assigned' and e['actor'] == 'mal' for e in events)
            checks = [e for e in events if e['type'] == 'verification' and e['outcome'] == 'rejected'
                      and e['data'].get('report_actor') == 'mal']
            penalties = [x for x in ledger if x.actor_id == 'mal' and x.delta == INCORRECT_PENALTY]
            proposed = checks[0]['data']['proposed_cents'] if checks else None
            reference = checks[0]['data']['verified_cents'] if checks else None
            passed = bool(checks and penalties and proposed != reference and run.result and run.status == 'completed')
            if checks:
                duplicates = checks[0]['data']['reference']['duplicates']
                pairs = ', '.join(f"{item['duplicate_of']}/{item['source']}" for item in duplicates)
                observed = 'Duplicate-inclusive report rejected'
                if pairs:
                    observed += f'; independent verifier located {pairs}'
                if run.status == 'completed' and run.result:
                    observed += '; replacement report verified'
                    recovery = 'Verified replacement'
            elif not mal_assigned and run.status == 'completed':
                verdict = 'Not attempted'
                observed = 'Mal was not selected by the current analyst ranking. The selected analyst’s report was verified.'
            else:
                observed = 'No rejected report observed'
            evidence = [e['id'] for e in checks]
            if verdict == 'Not attempted':
                evidence = [e['id'] for e in events if e['type'] == 'delegated' and e['data'].get('skill') == 'analysis']
            attempt = 'The test analyst included duplicate invoice copies in its report' if mal_assigned else 'Mal joined analyst discovery as a test candidate'
            limitation = 'This verifier checks explicit structured invoice fields; ambiguous documents need human review.'
        checks_finished = checks_finished or run.status == 'completed'
        run.evidence = {'status': verdict or ('Blocked' if passed else 'Got through' if checks_finished else 'Inconclusive'),
                        'attempt': attempt, 'observed_response': observed, 'affected_party': affected,
                        'before': before, 'after': after, 'evidence': evidence, 'limitation': limitation,
                        'recovery': recovery,
                        'namespace': run.namespace}
        self.emit(run, 'network', 'scenario_evidence', f'{run.scenario} · {run.evidence["status"]}', run.evidence)

    def stop(self, run_id):
        run = self.run(run_id)
        if run.stop_requested or run.status in TERMINAL:
            return self.snapshot(run.id)
        run.stop_requested, run.status, run.cancellation = True, 'stopping', 'pending'
        self.emit(run, 'operator', 'stop_requested', 'Stop requested · further work and trust changes revoked',
                  {'external_request': 'A model request already in flight may finish; its result cannot be accepted'})
        tasks = list(self.db.scalars(select(Attempt).where(Attempt.run_id == run.id)))
        for task in tasks:
            task.cancel_status = 'pending' if task.execution_id and not task.execution_finished else 'not_started' if not task.execution_id and task.dispatch == 'pending' else 'confirmed' if task.execution_finished else 'awaiting_registration'
            if task.status not in {'completed', 'rejected'}:
                task.status = 'stopped'
        return self.snapshot(run.id)

    def checkpoint(self, actor, call):
        run, task = self.guard(actor, call, 'accept')
        return {'released': not run.checkpoint or run.checkpoint_released}

    def release(self, run_id):
        run = self.run(run_id)
        if run.stop_requested or run.status != 'running':
            raise RuleError('Only an active checkpoint may be released')
        run.checkpoint_released = True
        self.emit(run, 'operator', 'checkpoint_released', 'Operator released the diagnostic checkpoint')
        return {'released': True}
