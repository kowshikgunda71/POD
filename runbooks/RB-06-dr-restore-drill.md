# RB-06: DR Restore Drill

**Trigger:** Quarterly + pre-launch + on-demand
**Owner:** DR Backup Job
**Target:** RPO <1h, RTO <2h

## Auto-executable steps
1. Spin up restore environment from latest R2 backup
2. Verify pg_dump integrity: `pg_restore --list backup.dump | head -50`
3. Run smoke tests against restored DB: `uv run pytest tests/ -m smoke -v`

## Human-required steps
- Confirm RPO/RTO measurements meet targets
- Sign off on restore drill completion in ops log
