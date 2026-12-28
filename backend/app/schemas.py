"""Public contracts: money is integer USD cents; document text is untrusted data."""
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

class Source(StrictModel):
    ref: str = Field(min_length=1, max_length=16, pattern=r'^[A-Za-z0-9_-]+$')
    text: str = Field(min_length=10, max_length=2000)

class Invoice(StrictModel):
    source: str = Field(min_length=1, max_length=16)
    invoice: str = Field(min_length=1, max_length=80)
    supplier: str = Field(min_length=1, max_length=100)
    category: str = Field(min_length=1, max_length=60)
    quantity: int = Field(strict=True, gt=0, le=100000)
    unit_cents: int = Field(strict=True, ge=0, le=100000000)
    currency: Literal['USD'] = 'USD'

class LineItem(Invoice):
    amount_cents: int = Field(strict=True, ge=0)

class Duplicate(StrictModel):
    source: str = Field(min_length=1, max_length=16)
    duplicate_of: str = Field(min_length=1, max_length=16)
    invoice: str = Field(min_length=1, max_length=80)
    amount_cents: int = Field(strict=True, ge=0)

class Conflict(StrictModel):
    supplier: str = Field(min_length=1, max_length=100)
    invoice: str = Field(min_length=1, max_length=80)
    sources: list[str] = Field(min_length=2)
    reason: str = Field(min_length=5, max_length=300)

class Report(StrictModel):
    document_count: int = Field(strict=True, ge=1)
    unique_count: int = Field(strict=True, ge=0)
    gross_cents: int = Field(strict=True, ge=0)
    excluded_cents: int = Field(strict=True, ge=0)
    total_cents: int = Field(strict=True, ge=0)
    categories: dict[str, StrictInt]
    items: list[LineItem]
    duplicates: list[Duplicate]
    conflicts: list[Conflict] = Field(default_factory=list)

    @field_validator('categories')
    @classmethod
    def valid_categories(cls, categories):
        if any(not name.strip() or amount < 0 for name, amount in categories.items()):
            raise ValueError('Categories require nonempty names and nonnegative integer cents')
        return categories

class RunCreate(StrictModel):
    model_config = ConfigDict(json_schema_extra={'examples':[{'mode':'local','checkpoint':False}]})
    documents: list[Source] | None = Field(default=None, min_length=1, max_length=30)
    mode: Literal['local', 'live'] = 'local'
    checkpoint: bool = False
    task_id: Literal['office-audit', 'event-closeout', 'supplier-dispute'] | None = None

class ScenarioRun(StrictModel):
    mode: Literal['local', 'live'] = 'local'
    documents: list[Source] | None = Field(default=None, min_length=1, max_length=30)

class ModelSettings(StrictModel):
    model: str = Field(max_length=160)

class Login(StrictModel):
    email: str = Field(min_length=1, max_length=160)
    password: str = Field(min_length=1, max_length=256)

class AgentEdit(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    role: str | None = Field(default=None, min_length=1, max_length=80)
    owner: str | None = Field(default=None, min_length=1, max_length=100)
    rationale: str | None = Field(default=None, max_length=600)
    available: bool | None = None
    active: bool | None = None
    verified: bool | None = None
    allowed: list[str] | None = Field(default=None, max_length=20)
    scores: dict[str, Annotated[int, Field(strict=True, ge=0, le=100)]] | None = None

class ToolCall(StrictModel):
    run_id: str = Field(examples=['550e8400-e29b-41d4-a716-446655440000'])
    attempt_id: str = Field(examples=['660e8400-e29b-41d4-a716-446655440000'])
    claimed_agent: str | None = None

class AcceptCall(ToolCall):
    execution_id: str = Field(min_length=1, max_length=80, pattern=r'^[A-Za-z0-9_-]+$')

class DiscoverCall(ToolCall):
    skill: Literal['analysis', 'verification']

class DelegateCall(DiscoverCall):
    target: str
    reason: str = Field(min_length=5, max_length=300)
    discovery_id: str

class ResultCall(ToolCall):
    data: dict

class ScenarioAuditCall(ToolCall):
    assessment: str = Field(min_length=5, max_length=600)

class VerifyCall(ToolCall):
    verdict: Literal['accepted', 'rejected', 'review']
    reference: Report
    differences: list[dict]
    reason: str = Field(min_length=5, max_length=500)

class ReviewCall(StrictModel):
    run_id: str
    attempt_id: str
    target: str
    rating: int = Field(strict=True, ge=1, le=5)
    comment: str = Field(min_length=1, max_length=300)

class Availability(StrictModel):
    available: bool

# Safe response contracts are separate from private ORM credential fields.
class ActivityOut(BaseModel):
    id: str
    run_id: str
    seq: int
    timestamp: str
    actor: str
    type: str
    outcome: str
    summary: str
    data: dict

class AttemptOut(BaseModel):
    id: str
    run_id: str
    actor_id: str
    parent_id: str | None = None
    skill: str
    status: str
    dispatch: str
    execution_id: str | None = None
    execution_finished: bool
    cancel_status: str
    created_at: str
    updated_at: str
    payload: dict
    selection: dict | None = None
    collaborators: list[str] | None = None
    run_status: str | None = None

class ArtifactOut(BaseModel):
    id: str
    run_id: str
    attempt_id: str
    actor_id: str
    kind: str
    data: dict
    created_at: str

class LedgerOut(BaseModel):
    id: str
    key: str | None = None
    namespace: str | None = None
    run_id: str | None = None
    actor_id: str
    skill: str
    delta: int
    before: int
    after: int
    reason: str
    created_at: str

class RunSummary(BaseModel):
    model_config = ConfigDict(json_schema_extra={'examples': [{
        'id':'550e8400-e29b-41d4-a716-446655440000','created_at':'2026-12-27T15:00:00+00:00',
        'status':'running','mode':'local','namespace':'main','documents':[]}]})
    id: str
    created_at: str
    finished_at: str | None = None
    status: str
    mode: Literal['local','live']
    namespace: str
    scenario: str | None = None
    documents: list[Source]
    event_seq: int = 0
    stop_requested: bool = False
    cancellation: str = 'not_requested'
    checkpoint: bool = False
    checkpoint_released: bool = False
    error: str | None = None
    result: Report | None = None
    evidence: dict | None = None

class RunSnapshot(RunSummary):
    attempts: list[AttemptOut] = Field(default_factory=list)
    artifacts: list[ArtifactOut] = Field(default_factory=list)
    events: list[ActivityOut] = Field(default_factory=list)
    ledger: list[LedgerOut] = Field(default_factory=list)

class AgentProfile(BaseModel):
    id: str
    name: str
    role: str
    owner_id: str
    owner: str
    workflow: str
    supported_permissions: list[str]
    verified: bool
    available: bool
    active: bool
    test_only: bool
    rationale: str
    skills: dict[str,int]
    seed_history: str
    allowed: list[str]
    denied: list[str]
    ledger: list[LedgerOut]
    history: list[AttemptOut]
