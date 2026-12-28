-- TrustMesh schema migration 001 (additive; generated from app.models).
-- Applied by app.db.migrate; never drop developer tables or volumes.


CREATE TABLE owners (
	id VARCHAR(80) NOT NULL, 
	name VARCHAR(100) NOT NULL, 
	registered_by VARCHAR NOT NULL, 
	PRIMARY KEY (id)
)

;


CREATE TABLE runs (
	id VARCHAR NOT NULL, 
	created_at VARCHAR NOT NULL, 
	finished_at VARCHAR, 
	status VARCHAR NOT NULL, 
	mode VARCHAR NOT NULL, 
	namespace VARCHAR NOT NULL, 
	scenario VARCHAR, 
	documents JSON NOT NULL, 
	event_seq INTEGER NOT NULL, 
	stop_requested BOOLEAN NOT NULL, 
	cancellation VARCHAR NOT NULL, 
	checkpoint BOOLEAN NOT NULL, 
	checkpoint_released BOOLEAN NOT NULL, 
	error TEXT, 
	result JSON, 
	evidence JSON, 
	PRIMARY KEY (id)
)

;


CREATE TABLE schema_migrations (
	version SERIAL NOT NULL, 
	PRIMARY KEY (version)
)

;


CREATE TABLE activity_events (
	id VARCHAR NOT NULL, 
	run_id VARCHAR NOT NULL, 
	seq INTEGER NOT NULL, 
	timestamp VARCHAR NOT NULL, 
	actor VARCHAR NOT NULL, 
	type VARCHAR NOT NULL, 
	outcome VARCHAR NOT NULL, 
	summary VARCHAR NOT NULL, 
	data JSON NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (run_id, seq), 
	FOREIGN KEY(run_id) REFERENCES runs (id)
)

;

CREATE INDEX ix_activity_events_run_id ON activity_events (run_id);


CREATE TABLE agents (
	id VARCHAR(40) NOT NULL, 
	name VARCHAR NOT NULL, 
	role VARCHAR NOT NULL, 
	owner_id VARCHAR(80) NOT NULL, 
	credential_hash VARCHAR NOT NULL, 
	workflow VARCHAR NOT NULL, 
	verified BOOLEAN NOT NULL, 
	available BOOLEAN NOT NULL, 
	active BOOLEAN NOT NULL, 
	test_only BOOLEAN NOT NULL, 
	rationale TEXT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(owner_id) REFERENCES owners (id), 
	UNIQUE (credential_hash)
)

;


CREATE TABLE assignments (
	id VARCHAR NOT NULL, 
	run_id VARCHAR NOT NULL, 
	actor_id VARCHAR(40) NOT NULL, 
	parent_id VARCHAR, 
	skill VARCHAR NOT NULL, 
	status VARCHAR NOT NULL, 
	dispatch VARCHAR NOT NULL, 
	execution_id VARCHAR, 
	execution_finished BOOLEAN NOT NULL, 
	cancel_status VARCHAR NOT NULL, 
	created_at VARCHAR NOT NULL, 
	updated_at VARCHAR NOT NULL, 
	payload JSON NOT NULL, 
	selection JSON, 
	PRIMARY KEY (id), 
	UNIQUE (parent_id, actor_id, skill), 
	FOREIGN KEY(run_id) REFERENCES runs (id), 
	FOREIGN KEY(actor_id) REFERENCES agents (id), 
	FOREIGN KEY(parent_id) REFERENCES assignments (id)
)

;

CREATE INDEX ix_assignments_run_id ON assignments (run_id);


CREATE TABLE capabilities (
	agent_id VARCHAR(40) NOT NULL, 
	skill VARCHAR NOT NULL, 
	seed_points INTEGER NOT NULL, 
	PRIMARY KEY (agent_id, skill), 
	FOREIGN KEY(agent_id) REFERENCES agents (id)
)

;


CREATE TABLE permissions (
	agent_id VARCHAR(40) NOT NULL, 
	action VARCHAR NOT NULL, 
	PRIMARY KEY (agent_id, action), 
	FOREIGN KEY(agent_id) REFERENCES agents (id)
)

;


CREATE TABLE reputation_events (
	id VARCHAR NOT NULL, 
	key VARCHAR NOT NULL, 
	namespace VARCHAR NOT NULL, 
	run_id VARCHAR NOT NULL, 
	actor_id VARCHAR(40) NOT NULL, 
	skill VARCHAR NOT NULL, 
	delta INTEGER NOT NULL, 
	before INTEGER NOT NULL, 
	after INTEGER NOT NULL, 
	reason VARCHAR NOT NULL, 
	created_at VARCHAR NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (key), 
	FOREIGN KEY(run_id) REFERENCES runs (id), 
	FOREIGN KEY(actor_id) REFERENCES agents (id)
)

;

CREATE INDEX ix_reputation_events_namespace ON reputation_events (namespace);


CREATE TABLE artifacts (
	id VARCHAR NOT NULL, 
	run_id VARCHAR NOT NULL, 
	attempt_id VARCHAR NOT NULL, 
	actor_id VARCHAR(40) NOT NULL, 
	kind VARCHAR NOT NULL, 
	data JSON NOT NULL, 
	created_at VARCHAR NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(run_id) REFERENCES runs (id), 
	UNIQUE (attempt_id), 
	FOREIGN KEY(attempt_id) REFERENCES assignments (id), 
	FOREIGN KEY(actor_id) REFERENCES agents (id)
)

;

CREATE INDEX ix_artifacts_run_id ON artifacts (run_id);


CREATE TABLE eligible_reviews (
	attempt_id VARCHAR NOT NULL, 
	reviewer VARCHAR(40) NOT NULL, 
	target VARCHAR(40) NOT NULL, 
	PRIMARY KEY (attempt_id, reviewer, target), 
	FOREIGN KEY(attempt_id) REFERENCES assignments (id), 
	FOREIGN KEY(reviewer) REFERENCES agents (id), 
	FOREIGN KEY(target) REFERENCES agents (id)
)

;


CREATE TABLE reviews (
	id VARCHAR NOT NULL, 
	run_id VARCHAR NOT NULL, 
	attempt_id VARCHAR NOT NULL, 
	reviewer VARCHAR(40) NOT NULL, 
	target VARCHAR(40) NOT NULL, 
	rating INTEGER NOT NULL, 
	comment VARCHAR NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (attempt_id, reviewer, target), 
	FOREIGN KEY(run_id) REFERENCES runs (id), 
	FOREIGN KEY(attempt_id) REFERENCES assignments (id), 
	FOREIGN KEY(reviewer) REFERENCES agents (id), 
	FOREIGN KEY(target) REFERENCES agents (id)
)

;


CREATE TABLE verification_outcomes (
	id VARCHAR NOT NULL, 
	attempt_id VARCHAR NOT NULL, 
	report_attempt_id VARCHAR NOT NULL, 
	verdict VARCHAR NOT NULL, 
	data JSON NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (attempt_id), 
	FOREIGN KEY(attempt_id) REFERENCES assignments (id), 
	FOREIGN KEY(report_attempt_id) REFERENCES assignments (id)
)

;
