from datetime import datetime, timezone

import pytest

from pod.contracts.evidence import ApprovalRecord, BundleTimestamps, PolicyDecision
from pod.evidence.bundler import build_bundle, persist_bundle, upload_bundle_to_r2


def _timestamps() -> BundleTimestamps:
    now = datetime(2026, 5, 7, 13, 0, tzinfo=timezone.utc)
    return BundleTimestamps(
        concept_created=now,
        design_rendered=now,
        approved=now,
        published=now,
    )


async def _bundle():
    return await build_bundle(
        concept_id="concept-1",
        store_id="store-1",
        listing_id="listing-1",
        marketplace="etsy",
        approval_chain=[
            ApprovalRecord(
                approval_id="approval:concept-1",
                decided_by="daisy",
                decision="approve",
                decided_at=datetime(2026, 5, 7, 12, 0, tzinfo=timezone.utc),
            )
        ],
        asset_urls=[],
        policy_decision=PolicyDecision(
            decision="pass",
            rationale="ok",
            checked_rules=["no_blocked_terms"],
        ),
        hermes_audit_refs=["audit"],
        timestamps=_timestamps(),
    )


@pytest.mark.asyncio
async def test_persist_bundle_inserts_payload_and_hash():
    class FakeSession:
        def __init__(self):
            self.statement = None
            self.committed = False

        async def execute(self, statement):
            self.statement = statement

        async def commit(self):
            self.committed = True

    session = FakeSession()
    bundle = await _bundle()

    await persist_bundle(bundle, session)

    compiled = session.statement.compile()
    assert compiled.params["evidence_bundle_id"] == bundle.evidence_bundle_id
    assert compiled.params["bundle_hash"] == bundle.bundle_hash
    assert compiled.params["payload"]["concept_id"] == "concept-1"
    assert session.committed is True


@pytest.mark.asyncio
async def test_upload_bundle_to_r2_puts_and_readbacks(monkeypatch):
    class FakeBody:
        def __init__(self, body: bytes):
            self._body = body

        def read(self):
            return self._body

    class FakeS3:
        def __init__(self):
            self.objects = {}

        def put_object(self, Bucket, Key, Body, ContentType):
            self.objects[(Bucket, Key)] = Body

        def get_object(self, Bucket, Key):
            return {"Body": FakeBody(self.objects[(Bucket, Key)])}

    fake_s3 = FakeS3()
    monkeypatch.setattr("pod.evidence.bundler.boto3.client", lambda *_, **__: fake_s3)

    class FakeSettings:
        r2_endpoint_url = "https://account.r2.cloudflarestorage.com"
        r2_access_key_id = "key"
        r2_secret_access_key = "secret"
        r2_bucket = "pod-assets"

    bundle = await _bundle()

    await upload_bundle_to_r2(bundle, FakeSettings())

    assert ("pod-assets", "evidence/store-1/concept-1.json") in fake_s3.objects
