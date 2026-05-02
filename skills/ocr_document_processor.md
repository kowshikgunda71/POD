---
name: ocr_document_processor
description: Extract and verify text from design assets, approval screenshots, and evidence PDFs
version: 1.0.0
roles: [evidence_bundle, listing_quality_auditor]
source_skill: productivity/ocr-and-documents
---

# OCR Document Processor Skill

## Purpose

When an evidence bundle references image or PDF assets, extract their text content
for policy compliance verification and audit completeness. Do not rely on
`asset_preview_url` metadata alone — verify the actual content when possible.

## Extraction Steps

### Step 1 — Identify Asset Type
- `.pdf`: use `pymupdf` / `marker-pdf` extraction path
- `.png` / `.jpg`: use Pillow + tesseract OCR
- `.svg`: parse as XML — no OCR needed
- Unknown type: flag as `unverifiable`, do not fail the bundle

### Step 2 — Extract Text
Run extraction and capture:
- `extracted_text`: raw string
- `page_count`: for PDFs
- `confidence`: OCR confidence if available (0.0–1.0)
- `warnings`: list of extraction warnings

### Step 3 — Policy Surface Check
After extraction, run a lightweight keyword scan:
- Flag any real judge names, court names, law firm names, or bar association marks.
- Flag any URLs that resolve to external domains not owned by the store.
- Flag any text that looks like legal advice ("consult an attorney for...").

### Step 4 — Append to Evidence
Add the extraction result as a new field `asset_ocr` in the evidence bundle.
Never replace existing asset metadata — append only.

## Output Contract

```json
{
  "asset_url": "string",
  "extracted_text": "string",
  "confidence": 0.0,
  "page_count": 1,
  "policy_flags": [],
  "warnings": [],
  "unverifiable": false
}
```

## Rules

- Never fail the full bundle because one asset is unverifiable.
- Policy flags are advisory — final decision remains with policy_node.
- If extraction confidence < 0.5, mark result `low_confidence: true`.
