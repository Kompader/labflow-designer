PRAGMA foreign_keys = ON;

CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL CHECK(role IN ('analyst','configurator','qa'))
);
CREATE TABLE products (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE batches (
    id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL REFERENCES products(id),
    code TEXT NOT NULL UNIQUE
);
CREATE TABLE methods (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE instruments (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    calibration_due TEXT NOT NULL
);
CREATE TABLE workflows (
    id INTEGER PRIMARY KEY,
    method_id INTEGER NOT NULL UNIQUE REFERENCES methods(id),
    name TEXT NOT NULL
);
CREATE TABLE workflow_versions (
    id INTEGER PRIMARY KEY,
    workflow_id INTEGER NOT NULL REFERENCES workflows(id),
    version INTEGER NOT NULL CHECK(version > 0),
    state TEXT NOT NULL CHECK(state IN ('draft','active','retired','rejected')),
    UNIQUE(workflow_id,version)
);
CREATE UNIQUE INDEX one_active_workflow ON workflow_versions(workflow_id) WHERE state='active';

CREATE TABLE workflow_steps (
    id INTEGER PRIMARY KEY,
    version_id INTEGER NOT NULL REFERENCES workflow_versions(id),
    position INTEGER NOT NULL CHECK(position > 0),
    kind TEXT NOT NULL CHECK(kind IN ('check','equipment','measurement','review')),
    label TEXT NOT NULL,
    instructions TEXT NOT NULL,
    UNIQUE(version_id,position)
);
CREATE TABLE specifications (
    id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL REFERENCES products(id),
    method_id INTEGER NOT NULL REFERENCES methods(id),
    UNIQUE(product_id,method_id)
);
CREATE TABLE specification_versions (
    id INTEGER PRIMARY KEY,
    specification_id INTEGER NOT NULL REFERENCES specifications(id),
    version INTEGER NOT NULL CHECK(version > 0),
    state TEXT NOT NULL CHECK(state IN ('draft','active','retired','rejected')),
    lower_limit TEXT,
    upper_limit TEXT,
    unit TEXT NOT NULL,
    factor TEXT NOT NULL,
    offset TEXT NOT NULL,
    CHECK(lower_limit IS NOT NULL OR upper_limit IS NOT NULL),
    UNIQUE(specification_id,version)
);
CREATE UNIQUE INDEX one_active_spec ON specification_versions(specification_id) WHERE state='active';

CREATE TABLE samples (
    id INTEGER PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES batches(id),
    code TEXT NOT NULL UNIQUE,
    received_at TEXT NOT NULL,
    received_by INTEGER NOT NULL REFERENCES users(id)
);
CREATE TABLE test_runs (
    id INTEGER PRIMARY KEY,
    sample_id INTEGER NOT NULL REFERENCES samples(id),
    method_id INTEGER NOT NULL REFERENCES methods(id),
    workflow_version_id INTEGER NOT NULL REFERENCES workflow_versions(id),
    specification_version_id INTEGER NOT NULL REFERENCES specification_versions(id),
    created_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(sample_id,method_id)
);
CREATE TABLE step_records (
    run_id INTEGER NOT NULL REFERENCES test_runs(id),
    step_id INTEGER NOT NULL REFERENCES workflow_steps(id),
    actor_id INTEGER NOT NULL REFERENCES users(id),
    completed_at TEXT NOT NULL,
    note TEXT NOT NULL,
    instrument_id INTEGER REFERENCES instruments(id),
    PRIMARY KEY(run_id,step_id)
);
CREATE TABLE results (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL UNIQUE REFERENCES test_runs(id),
    raw_value TEXT NOT NULL,
    calculated_value TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK(outcome IN ('WITHIN','OUTSIDE')),
    entered_by INTEGER NOT NULL REFERENCES users(id),
    entered_at TEXT NOT NULL
);
CREATE TABLE change_requests (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('workflow','specification')),
    workflow_base INTEGER REFERENCES workflow_versions(id),
    workflow_draft INTEGER REFERENCES workflow_versions(id),
    specification_base INTEGER REFERENCES specification_versions(id),
    specification_draft INTEGER REFERENCES specification_versions(id),
    reason TEXT NOT NULL,
    impact TEXT NOT NULL,
    risk TEXT NOT NULL CHECK(risk IN ('low','medium','high')),
    requested_by INTEGER NOT NULL REFERENCES users(id),
    requested_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('submitted','approved','rejected','implemented')),
    reviewed_by INTEGER REFERENCES users(id),
    review_note TEXT,
    reviewed_at TEXT,
    implemented_at TEXT,
    CHECK((kind='workflow' AND workflow_base IS NOT NULL AND workflow_draft IS NOT NULL
        AND specification_base IS NULL AND specification_draft IS NULL)
       OR (kind='specification' AND specification_base IS NOT NULL AND specification_draft IS NOT NULL
        AND workflow_base IS NULL AND workflow_draft IS NULL)),
    CHECK(reviewed_by IS NULL OR reviewed_by <> requested_by)
);
CREATE TABLE validation_checks (
    id INTEGER PRIMARY KEY,
    change_id INTEGER NOT NULL REFERENCES change_requests(id),
    title TEXT NOT NULL,
    expected TEXT NOT NULL,
    outcome TEXT CHECK(outcome IN ('pass','fail')),
    evidence TEXT,
    tested_by INTEGER REFERENCES users(id),
    tested_at TEXT
);
CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    actor_id INTEGER NOT NULL REFERENCES users(id),
    event TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    detail TEXT NOT NULL
);
-- No edit/delete endpoints in the app; these triggers also catch accidental SQL edits.
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_log BEGIN SELECT RAISE(ABORT,'audit records are append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_log BEGIN SELECT RAISE(ABORT,'audit records are append-only'); END;
CREATE TRIGGER result_no_update BEFORE UPDATE ON results BEGIN SELECT RAISE(ABORT,'result records are immutable'); END;
CREATE TRIGGER result_no_delete BEFORE DELETE ON results BEGIN SELECT RAISE(ABORT,'result records are immutable'); END;
CREATE TRIGGER step_no_update BEFORE UPDATE ON step_records BEGIN SELECT RAISE(ABORT,'completed steps are immutable'); END;
CREATE TRIGGER step_no_delete BEFORE DELETE ON step_records BEGIN SELECT RAISE(ABORT,'completed steps are immutable'); END;
CREATE INDEX run_sample ON test_runs(sample_id);
CREATE INDEX audit_entity ON audit_log(entity,entity_id,id);
-- A version carries its original configuration; activation only changes state.
CREATE TRIGGER spec_no_edit BEFORE UPDATE OF specification_id,version,lower_limit,upper_limit,unit,factor,offset ON specification_versions
BEGIN SELECT RAISE(ABORT,'create a new specification version'); END;
CREATE TRIGGER workflow_version_no_edit BEFORE UPDATE OF workflow_id,version ON workflow_versions
BEGIN SELECT RAISE(ABORT,'create a new workflow version'); END;
CREATE TRIGGER workflow_steps_no_edit BEFORE UPDATE ON workflow_steps
BEGIN SELECT RAISE(ABORT,'create a new workflow version'); END;
CREATE TRIGGER workflow_steps_no_delete BEFORE DELETE ON workflow_steps
BEGIN SELECT RAISE(ABORT,'create a new workflow version'); END;
