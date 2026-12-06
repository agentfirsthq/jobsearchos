# Profile

## Target

Senior backend engineer roles building reliable distributed systems. Remote-first
companies in the EU, ideally working on developer tools or data infrastructure.

## Strengths

- Designing event-driven services that stay simple under load.
- Turning vague reliability problems into measurable SLOs.
- Mentoring engineers and writing documentation people actually read.
- Python, Go, PostgreSQL, Kafka, Kubernetes.

## Deal-breakers

- On-call rotations without compensation or a clear escalation path.
- Fully onsite roles outside my home country.
- Companies with no remote work policy for the engineering team.

## Stories

### Cut checkout latency in half

Situation: checkout p99 latency had crept to 1.8s and conversion was dropping.
Task: bring p99 under 900ms without a rewrite.
Action: profiled the request path, replaced synchronous calls with a batched worker,
and added per-endpoint latency budgets.
Result: p99 fell to 780ms and checkout conversion recovered by 6%.

### Migrated the billing pipeline with zero downtime

Situation: the legacy billing pipeline could not keep up with ten times the volume.
Task: move to a partitioned event pipeline while transactions kept flowing.
Action: ran dual writes behind a feature flag, backfilled history, and compared totals
nightly before cutting over.
Result: migrated 400M events with zero billing discrepancies and no maintenance window.
