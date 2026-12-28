"""Small relational fact model; unique keys enforce outcome and ledger idempotency."""
from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import Boolean, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

def uid():
    return str(uuid4())

def now():
    return datetime.now(timezone.utc).isoformat()

class Base(DeclarativeBase):
    pass

class Migration(Base):
    __tablename__ = 'schema_migrations'
    version: Mapped[int] = mapped_column(primary_key=True)

class Owner(Base):
    __tablename__ = 'owners'
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    registered_by: Mapped[str] = mapped_column(default='operator · synthetic seed')

class Agent(Base):
    __tablename__ = 'agents'
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str]
    role: Mapped[str]
    owner_id: Mapped[str] = mapped_column(ForeignKey('owners.id'))
    credential_hash: Mapped[str] = mapped_column(unique=True)
    workflow: Mapped[str]
    verified: Mapped[bool] = mapped_column(Boolean, default=True)
    available: Mapped[bool] = mapped_column(Boolean, default=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    test_only: Mapped[bool] = mapped_column(Boolean, default=False)
    rationale: Mapped[str] = mapped_column(Text)

class Capability(Base):
    __tablename__ = 'capabilities'
    agent_id: Mapped[str] = mapped_column(ForeignKey('agents.id'), primary_key=True)
    skill: Mapped[str] = mapped_column(primary_key=True)
    seed_points: Mapped[int] = mapped_column(Integer, default=0)

class Permission(Base):
    __tablename__ = 'permissions'
    agent_id: Mapped[str] = mapped_column(ForeignKey('agents.id'), primary_key=True)
    action: Mapped[str] = mapped_column(primary_key=True)

class Run(Base):
    __tablename__ = 'runs'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    created_at: Mapped[str] = mapped_column(default=now)
    finished_at: Mapped[str | None]
    status: Mapped[str] = mapped_column(default='running')
    mode: Mapped[str] = mapped_column(default='local')
    namespace: Mapped[str] = mapped_column(default='main')
    scenario: Mapped[str | None]
    documents: Mapped[list] = mapped_column(JSON)
    event_seq: Mapped[int] = mapped_column(default=0)
    stop_requested: Mapped[bool] = mapped_column(default=False)
    cancellation: Mapped[str] = mapped_column(default='not_requested')
    checkpoint: Mapped[bool] = mapped_column(default=False)
    checkpoint_released: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict | None] = mapped_column(JSON)
    evidence: Mapped[dict | None] = mapped_column(JSON)

class Attempt(Base):
    __tablename__ = 'assignments'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    run_id: Mapped[str] = mapped_column(ForeignKey('runs.id'), index=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey('agents.id'))
    parent_id: Mapped[str | None] = mapped_column(ForeignKey('assignments.id'))
    skill: Mapped[str]
    status: Mapped[str] = mapped_column(default='pending')
    dispatch: Mapped[str] = mapped_column(default='pending')
    execution_id: Mapped[str | None]
    execution_finished: Mapped[bool] = mapped_column(default=False)
    cancel_status: Mapped[str] = mapped_column(default='not_requested')
    created_at: Mapped[str] = mapped_column(default=now)
    updated_at: Mapped[str] = mapped_column(default=now)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    selection: Mapped[dict | None] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint('parent_id', 'actor_id', 'skill'),)

class Artifact(Base):
    __tablename__ = 'artifacts'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    run_id: Mapped[str] = mapped_column(ForeignKey('runs.id'), index=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey('assignments.id'), unique=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey('agents.id'))
    kind: Mapped[str]
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(default=now)

class Verification(Base):
    __tablename__ = 'verification_outcomes'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    attempt_id: Mapped[str] = mapped_column(ForeignKey('assignments.id'), unique=True)
    report_attempt_id: Mapped[str] = mapped_column(ForeignKey('assignments.id'))
    verdict: Mapped[str]
    data: Mapped[dict] = mapped_column(JSON)

class ReputationEvent(Base):
    __tablename__ = 'reputation_events'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    key: Mapped[str] = mapped_column(unique=True)
    namespace: Mapped[str] = mapped_column(index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey('runs.id'))
    actor_id: Mapped[str] = mapped_column(ForeignKey('agents.id'))
    skill: Mapped[str]
    delta: Mapped[int]
    before: Mapped[int]
    after: Mapped[int]
    reason: Mapped[str]
    created_at: Mapped[str] = mapped_column(default=now)

class ReputationAdjustment(Base):
    __tablename__ = 'reputation_adjustments'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    actor_id: Mapped[str] = mapped_column(ForeignKey('agents.id'), index=True)
    skill: Mapped[str]
    delta: Mapped[int]
    before: Mapped[int]
    after: Mapped[int]
    reason: Mapped[str] = mapped_column(default='Score edited by operator')
    created_at: Mapped[str] = mapped_column(default=now)

class ReviewEligibility(Base):
    __tablename__ = 'eligible_reviews'
    attempt_id: Mapped[str] = mapped_column(ForeignKey('assignments.id'), primary_key=True)
    reviewer: Mapped[str] = mapped_column(ForeignKey('agents.id'), primary_key=True)
    target: Mapped[str] = mapped_column(ForeignKey('agents.id'), primary_key=True)

class Review(Base):
    __tablename__ = 'reviews'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    run_id: Mapped[str] = mapped_column(ForeignKey('runs.id'))
    attempt_id: Mapped[str] = mapped_column(ForeignKey('assignments.id'))
    reviewer: Mapped[str] = mapped_column(ForeignKey('agents.id'))
    target: Mapped[str] = mapped_column(ForeignKey('agents.id'))
    rating: Mapped[int]
    comment: Mapped[str]
    __table_args__ = (UniqueConstraint('attempt_id', 'reviewer', 'target'),)

class Event(Base):
    __tablename__ = 'activity_events'
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    run_id: Mapped[str] = mapped_column(ForeignKey('runs.id'), index=True)
    seq: Mapped[int]
    timestamp: Mapped[str] = mapped_column(default=now)
    actor: Mapped[str]
    type: Mapped[str]
    outcome: Mapped[str]
    summary: Mapped[str]
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (UniqueConstraint('run_id', 'seq'),)
