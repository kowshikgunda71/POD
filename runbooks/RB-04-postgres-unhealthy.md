# RB-04: Postgres Unhealthy

**Trigger:** pg_isready fail OR replication lag >60s (Alert A3)
**Owner:** Postgres + DR job

## Auto-executable steps
1. Pause publish queue: `redis-cli SET pod:queue:publish:paused 1`
2. Test read-replica failover readiness: `pg_isready -h replica-host -p 5432`

## Human-required steps
- Approve failover OR explicitly choose to wait for primary recovery
- Sign off on data integrity check post-failover
