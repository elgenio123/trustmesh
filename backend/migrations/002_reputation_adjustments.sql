-- Operator score edits are kept separately from run events.
CREATE TABLE IF NOT EXISTS reputation_adjustments (
    id VARCHAR PRIMARY KEY,
    actor_id VARCHAR NOT NULL REFERENCES agents(id),
    skill VARCHAR NOT NULL,
    delta INTEGER NOT NULL,
    before INTEGER NOT NULL,
    after INTEGER NOT NULL,
    reason VARCHAR NOT NULL,
    created_at VARCHAR NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_reputation_adjustments_actor_id ON reputation_adjustments(actor_id);
