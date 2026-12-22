# LabFlow Designer

A small QC application for setting up test procedures, recording results and handling changes to the configuration. Python, SQLite and plain HTML/CSS/JS.

## The case

A fictional pharmaceutical QC lab tests paracetamol and ibuprofen batches. The analysts work from predefined methods, but the lab has two recurring problems:

- Test instructions change. Adding an equipment check or a worksheet check shouldn't require rewriting the application.
- The limits used to evaluate a result change too. An updated specification shouldn't alter the interpretation of a result that was already recorded under an earlier revision.

The idea was to separate the **configuration** (what should happen) from the **execution records** (what actually happened). Then put a small change request process between a proposed configuration and the one the lab uses.

The data, actors, methods and limits are made up. The application is a local demonstration, not a validated lab system.

## Running it

Python 3.10 or later. No packages to install.

```bash
python app.py
```

Open http://127.0.0.1:8000 in a browser. The first run creates `labflow.db` with three sample tests and some master data. Changes persist between sessions.

Use `python app.py --db demo2.db` for a fresh demonstration or `--port 8080` if port 8000 is already in use.

```bash
python -m unittest discover -v
```

## Requirements

| Lab requirement | Implementation |
|---|---|
| Register a sample against a known batch | Product → batch → sample relationships |
| Assign the right tests | Each product/method pair has a specification; each method has a workflow |
| Change the sequence without editing the application | Ordered, typed workflow steps stored in SQL |
| Prevent skipping required steps | The backend selects the first incomplete step |
| Check equipment calibration status | Equipment step checks an instrument's due date |
| Calculate and assess the result | Versioned limits, unit, multiplier and offset |
| Independently review the result | Analyst records it; QA reviews it |
| Control changes | Draft, evidence, review, activation |
| Keep old results interpretable | Each test references its original versions |
| Retrieve results and pending work | SQL views, saved queries, CSV and a printable test report |

## How the pieces fit together

```mermaid
flowchart LR
  A[Workflow designer] --> B[Draft workflow version]
  C[Specification editor] --> D[Draft specification version]
  B --> E[Change request]
  D --> E
  E --> F[Validation evidence]
  F --> G{QA review}
  G -->|Approved| H[Activate new version]
  G -->|Rejected| J[Keep draft inactive]
  H --> K[(Active configuration)]
  K -->|Pin version IDs| L[Register sample and assign test]
  L --> M[Execute ordered steps]
  M --> N[Record result]
  N --> O[Independent review]
  O --> P[SQL reports]
  M --> Q[(Execution records)]
  Q --> P
```

LabFlow is deliberately split into a small browser interface, a Python service and a SQLite database. The browser renders forms and calls the HTTP endpoints. The Python side decides which steps are allowed and performs the calculation. SQL stores the source records and returns work queues, result summaries and changes.

### Database model

```mermaid
erDiagram
  PRODUCTS ||--o{ BATCHES : contains
  BATCHES ||--o{ SAMPLES : provides
  SAMPLES ||--o{ TEST_RUNS : assigned
  METHODS ||--o{ TEST_RUNS : defines
  METHODS ||--|| WORKFLOWS : describes
  WORKFLOWS ||--o{ WORKFLOW_VERSIONS : revisions
  WORKFLOW_VERSIONS ||--o{ WORKFLOW_STEPS : contains
  PRODUCTS ||--o{ SPECIFICATIONS : has
  METHODS ||--o{ SPECIFICATIONS : applies
  SPECIFICATIONS ||--o{ SPECIFICATION_VERSIONS : revisions
  WORKFLOW_VERSIONS ||--o{ TEST_RUNS : pinned
  SPECIFICATION_VERSIONS ||--o{ TEST_RUNS : pinned
  TEST_RUNS ||--o{ STEP_RECORDS : records
  WORKFLOW_STEPS ||--o{ STEP_RECORDS : completes
  TEST_RUNS ||--o| RESULTS : produces
  INSTRUMENTS o|--o{ STEP_RECORDS : used
  USERS ||--o{ STEP_RECORDS : records
  USERS ||--o{ RESULTS : enters
  CHANGE_REQUESTS ||--o{ VALIDATION_CHECKS : requires
  USERS ||--o{ CHANGE_REQUESTS : requests
  USERS ||--o{ AUDIT_LOG : acts
  WORKFLOW_VERSIONS o|--o{ CHANGE_REQUESTS : base_or_draft
  SPECIFICATION_VERSIONS o|--o{ CHANGE_REQUESTS : base_or_draft
```

The version relationships are the important part. A workflow has a stable ID, but each revision has a different version ID. The same applies to specifications.

| Table | Primary key | Important foreign keys / purpose |
|---|---|---|
| users | id | Three selectable demo roles |
| products | id | Product master data |
| batches | id | product_id |
| methods | id | Test master data |
| instruments | id | Calibration due date |
| workflows | id | method_id (unique) |
| workflow_versions | id | workflow_id; version and state |
| workflow_steps | id | version_id; sequence and step type |
| specifications | id | product_id + method_id (unique pair) |
| specification_versions | id | specification_id; limits, formula, revision state |
| samples | id | batch_id, received_by |
| test_runs | id | sample_id, method_id, workflow_version_id, specification_version_id |
| step_records | run_id + step_id | actor_id, instrument_id (if applicable) |
| results | id | run_id (unique), entered_by |
| change_requests | id | Either workflow base/draft IDs or specification base/draft IDs; requester and reviewer |
| validation_checks | id | change_id, tested_by |
| audit_log | id | actor_id; event and referenced record |

See [schema.sql](sql/schema.sql) for the actual constraints. A partial unique index restricts each workflow or specification to one active version. Each sample/test combination is unique. Foreign keys are enabled for every connection.

### Why not store the active limits on the test method?

A method can apply to different products, and their specifications aren't necessarily identical. Also, the current limit is not the same thing as the limit that was applicable when an older test was assigned.

For example:

| Entity | Record |
|---|---|
| Product | Paracetamol 500 mg |
| Method | Assay |
| Specification | Product + assay |
| Specification v1 | 95–105% |
| Specification v2 | 99–102% (hypothetical proposed revision) |
| Test of S-001 | References v1 |
| New test after activation | References v2 |

A measured 98.7% remains within the fictional v1 limits. The same value under v2 is outside the new limits. Old results should not be retroactively reclassified just because someone activated a revision.

The test therefore stores the **foreign keys of both approved configuration versions at registration**. The result table stores the raw value, calculated value, outcome and actor. The report joins through the pinned version rather than looking up whatever version is active today.

## Workflow configuration

Four step types were enough for this example:

| Type | What it does |
|---|---|
| Checklist | Record a required observation |
| Equipment | Choose an instrument; block overdue calibration |
| Measurement | Record a number and calculate the result |
| Review | Independently review the result; acknowledge an outside-specification flag |

The workflow editor allows adding, removing and moving steps. The service requires exactly one measurement and one final review; it rejects a request to complete anything other than the next pending step.

Example step records for the seeded assay:

| Position | Step type | Label |
|---:|---|---|
| 1 | check | Confirm sample identity |
| 2 | equipment | Verify equipment |
| 3 | measurement | Enter measurement |
| 4 | review | Independent result review |

The labels and instructions are separate from step types, so the lab can alter the wording or add another check without implementing a new handler. The scope is a linear procedure, not a general workflow engine with conditional branches.

### Execution logic

```mermaid
flowchart TD
  A[Select sample and method] --> B[Save active workflow and spec IDs]
  B --> C[Find first incomplete step]
  C --> D{Step type}
  D -->|Checklist| E[Store observation]
  D -->|Equipment| F{Calibration current?}
  F -->|No| X[Block step]
  F -->|Yes| E
  D -->|Measurement| G[Calculate raw x factor + offset]
  G --> H{Within pinned limits?}
  H -->|Yes| I[Record WITHIN]
  H -->|No| J[Record OUTSIDE]
  I --> K[Store immutable step record]
  J --> K
  E --> K
  K --> C
  D -->|Review| M[Require QA role and separate result entry]
  M --> N[Record review and finish test]
  N --> O[Printable test summary]
```

Calculation is limited to a numeric multiplier and offset; arbitrary formulas are not evaluated. Inclusive limits are compared using Python Decimal before formatting the result. One-sided limits are supported. An OUTSIDE result is still visible after review and isn't a release decision.

## Change control example

```mermaid
stateDiagram-v2
  [*] --> Submitted: draft configuration saved
  Submitted --> Submitted: record validation evidence
  Submitted --> Approved: independent QA review / all checks pass
  Submitted --> Rejected: QA rejects
  Approved --> Implemented: configurator activates
  Rejected --> [*]
  Implemented --> [*]
```

The proposed revision is stored as a draft. It isn't used for tests yet. The request includes a reason, impact assessment, risk classification and three example validation checks. A configurator or analyst records actual evidence. QA can approve only if every check passes; no automated claim of a validated system is made.

When implementing, the service checks the base version is still active. This avoids approving two competing revisions and accidentally activating the second one against an outdated configuration. Retiring the old version and activating the new one are part of one database transaction.

The audit table records registration, test assignment, result entry, completed steps, validation observations and each change transition. Triggers block edits to result records and audit rows. This is an application-level demonstration, not a tamper-proof regulated audit trail.

## SQL and reports

The views in [reports.sql](sql/reports.sql) are useful for both the interface and standalone SQL exploration. For example, the work queue joins the sample, batch, product, test method, configuration revisions and result:

```sql
SELECT sample, batch, method, spec_version, result, outcome
FROM test_overview
WHERE status = 'Awaiting review'
ORDER BY created_at;
```

Why use a view? It keeps the logic for the test status and pinned version relationships in one place instead of copying the same joins into several pages.

To count tests per batch:

```sql
SELECT batch, product, COUNT(*) AS tests,
       SUM(CASE WHEN status = 'Reviewed' THEN 1 ELSE 0 END) AS reviewed
FROM test_overview
GROUP BY batch, product
ORDER BY batch;
```

The report screen shows the underlying SQL and allows CSV downloads. It includes all tests, outstanding tests, pending review, outside-spec results, batch summaries, turnaround time, calibration status, change requests and audit history. A reviewed test also has a printable HTML summary with the applicable versions and step records.

## Demo walkthrough

The first database comes with three fictional tests:

| Sample | Product / batch | Result | Status |
|---|---|---|---|
| S-001 | Paracetamol / PAR-26001 | 98.7%, within v1 limits | Reviewed |
| S-002 | Paracetamol / PAR-26002 | 93.6%, outside v1 limits | Awaiting review |
| S-003 | Ibuprofen / IBU-26001 | Not yet measured | In progress |

Try this:

1. Select **Sophie (analyst)**. Register a new sample for PAR-26001 and select Assay and/or Dissolution.
2. Open its test. Complete the checklist and equipment step, enter a fictional result, then switch to **Robin (QA)** to review it.
3. Switch to **Alex (configuration)**. Open the Workflow designer, insert a worksheet check before measurement and submit a change request.
4. Record actual observations for the example validation checks and switch to Robin to approve. Alex can now activate the approved version.
5. Repeat with a specification revision (e.g. tighten the fictional assay limits to 99–102). Register a new sample after activation. Compare the old and new version IDs; the old reviewed test will still be attached to v1.
6. Open SQL reports and compare outside-spec results and the audit history.

The test users in the dropdown are simulated identities, not real accounts. The workflow and scope restrictions are checked on the server.

## Source files

| File | What is in it |
|---|---|
| `sql/schema.sql` | Tables, constraints, indexes and immutability triggers |
| `sql/reports.sql` | Five reporting views |
| `labflow.py` | Data access, ordered execution, calculation and change-control rules |
| `app.py` | Local HTTP API, CSV downloads and printable summary |
| `web/` | Browser interface |
| `test_labflow.py` | Automated unit and HTTP integration tests |
| `docs/validation.md` | Example test matrix and manual walkthrough |

## Things left out

- Real authentication, access administration and electronic signatures. The role switch is only for demonstrating the rules.
- Instrument integration and method-specific equipment qualification. Equipment selection checks the illustrative calibration date only.
- A full OOS investigation, CAPA and deviation workflow, batch release and signed CoA.
- Conditional workflow branching, parallel execution, amendments of laboratory results and migration of in-flight test records.
- Regulatory validation, formal retention, backup, disaster recovery or tamper-resistant records.

The server listens only on localhost. This project should not be used with real QC data or deployed to a shared network without substantial further work.
