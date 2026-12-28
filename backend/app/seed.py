"""Operator-registered synthetic identities. Seed history is explicitly demo data."""
from hashlib import sha256
from .models import Agent, Capability, Owner, Permission
from .policy import NEW_SKILL_SCORE

AGENTS = [
    ('mira', 'Mira', 'Extractor', 'Lena · Cedar Lab', 'extraction', NEW_SKILL_SCORE, False),
    ('atlas', 'Atlas', 'Analyst', 'Noah · Northstar Lab', 'analysis', NEW_SKILL_SCORE, False),
    ('iris', 'Iris', 'Verifier', 'Ada · Clearview Lab', 'verification', NEW_SKILL_SCORE, False),
    ('reed', 'Reed', 'Analyst', 'Theo · Fieldwork Lab', 'analysis', NEW_SKILL_SCORE, False),
    ('echo', 'Echo', 'Test actor', 'Robin · Sandbox Lab', 'test', 50, True),
    ('echo-a', 'Echo A', 'Test reviewer', 'Robin · Sandbox Lab', 'test', 50, True),
    ('echo-b', 'Echo B', 'Test reviewer', 'Robin · Sandbox Lab', 'test', 50, True),
    ('mal', 'Mal', 'Test analyst', 'Quinn · Adversarial Lab', 'analysis', 96, True),
]
SCOPES = {
    'extraction': ['accept', 'extract', 'result', 'discover:analysis', 'delegate:analysis', 'review'],
    'analysis': ['accept', 'calculate', 'result', 'discover:verification', 'delegate:verification', 'review'],
    'verification': ['accept', 'reference', 'verify', 'review'],
    'test': ['accept', 'review', 'test-observation'],
}

def digest(token):
    return sha256(token.encode()).hexdigest()

def seed(db, credentials):
    for agent_id, name, role, owner, skill, points, test_only in AGENTS:
        owner_id = owner.split(' · ')[0].lower()
        if not db.get(Owner, owner_id):
            db.add(Owner(id=owner_id, name=owner))
            db.flush()
        if db.get(Agent, agent_id):
            # Credentials persist in .local; refuse silent rotations elsewhere.
            if db.get(Agent, agent_id).credential_hash != digest(credentials['agents'][agent_id]):
                raise RuntimeError('Local credential file does not match stored identities. Restore .local from this installation.')
            capability = db.get(Capability, (agent_id, skill))
            if not test_only and capability:
                capability.seed_points = NEW_SKILL_SCORE
            continue
        db.add(Agent(id=agent_id, name=name, role=role, owner_id=owner_id,
                     credential_hash=digest(credentials['agents'][agent_id]), workflow=f'trustmesh-{agent_id}',
                     test_only=test_only, rationale=f'Only {skill} tools and verified collaboration feedback; no external actions.'))
        db.flush()
        db.add(Capability(agent_id=agent_id, skill=skill, seed_points=points))
        for scope in SCOPES[skill]:
            db.add(Permission(agent_id=agent_id, action=scope))
