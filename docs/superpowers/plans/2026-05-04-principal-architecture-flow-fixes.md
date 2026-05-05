# Principal Architecture Flow Fixes

## Review Findings

This review followed the agentic owner-edit implementation and focused on approval, edit, and publish correctness.

### Flaw 1: Edited approval packet can publish stale checkpoint data

Owner-edit submit updates `listings.metadata` and refreshes the review packet, but workflow resume still continues from the LangGraph checkpoint saved before owner edits. A shop owner could approve a revised packet while `publish_node` uses the old checkpoint state.

Fix: hydrate `publish_node` from the latest persisted listing metadata before building the evidence bundle or publishing.

### Flaw 2: Concurrent edit drafts can overwrite newer owner changes

Multiple draft edits can exist for the same approval. Submitting draft B updates the approval version, but draft A can still be submitted later and overwrite the newer metadata.

Fix: store the base approval design version on each draft, reject stale submissions, and mark sibling drafts as superseded when one draft is submitted.

### Flaw 3: Owner-edit audit context can be dropped on publish persistence

`owner_edit` metadata is added at draft submit time but `_listing_metadata()` did not preserve it on later workflow persistence.

Fix: include `owner_edit` in persisted listing metadata keys.

## Patch Plan

1. Add `base_design_version_id` to `owner_edit_drafts`.
2. Store the current approval `design_version_id` when creating an edit draft.
3. Reject draft submit if draft base version no longer matches the current approval version.
4. Supersede other draft rows for the same concept after one draft is submitted.
5. Hydrate publish state from latest `listings.metadata`.
6. Add tests for stale draft rejection and publish hydration.
