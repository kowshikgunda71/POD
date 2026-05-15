"""Tests for concept store CRUD."""

from unittest.mock import AsyncMock, MagicMock

from pod.concepts.store import (
    add_candidate,
    add_score,
    get_candidate,
    get_scores,
    list_candidates,
    update_candidate_status,
)


def _mock_session(first_result=None, all_results=None):
    session = AsyncMock()
    result = MagicMock()
    result.mappings.return_value.first.return_value = first_result
    result.mappings.return_value.all.return_value = all_results or []
    session.execute.return_value = result
    return session


class TestAddCandidate:
    async def test_returns_candidate_id(self):
        session = _mock_session()
        cid = await add_candidate(
            session,
            store_id="store-1",
            concept_text="Lawyer mug: I Object",
            tags=["lawyer", "mug"],
            source="manual",
        )
        assert cid.startswith("candidate:")
        session.execute.assert_called_once()
        session.commit.assert_called_once()

    async def test_defaults_source_manual(self):
        session = _mock_session()
        cid = await add_candidate(
            session,
            store_id="store-1",
            concept_text="Some concept",
        )
        assert cid.startswith("candidate:")


class TestGetCandidate:
    async def test_returns_none_when_not_found(self):
        session = _mock_session(first_result=None)
        result = await get_candidate(session, "candidate:missing")
        assert result is None

    async def test_returns_dict_when_found(self):
        row = MagicMock()
        row.__iter__ = MagicMock(
            return_value=iter([("candidate_id", "candidate:abc"), ("store_id", "s1")])
        )
        session = _mock_session(first_result=row)
        result = await get_candidate(session, "candidate:abc")
        assert result is not None


class TestListCandidates:
    async def test_returns_list(self):
        session = _mock_session(all_results=[])
        result = await list_candidates(session, store_id="store-1")
        assert isinstance(result, list)
        session.execute.assert_called_once()

    async def test_filters_by_status(self):
        session = _mock_session(all_results=[])
        await list_candidates(session, store_id="store-1", status="pending")
        session.execute.assert_called_once()


class TestUpdateCandidateStatus:
    async def test_calls_update_and_commit(self):
        session = _mock_session()
        await update_candidate_status(session, "candidate:abc", "scored")
        session.execute.assert_called_once()
        session.commit.assert_called_once()


class TestAddScore:
    async def test_returns_score_id(self):
        session = _mock_session()
        sid = await add_score(
            session,
            candidate_id="candidate:abc",
            scored_by="concept_batch_scorer",
            score=0.85,
            confidence=0.9,
            rationale="Strong law-humor angle, unique hook",
            tags_suggested=["lawyer", "funny"],
        )
        assert sid.startswith("score:")
        assert session.execute.call_count == 2  # insert score + update candidate status
        session.commit.assert_called_once()


class TestGetScores:
    async def test_returns_list(self):
        session = _mock_session(all_results=[])
        result = await get_scores(session, "candidate:abc")
        assert isinstance(result, list)
