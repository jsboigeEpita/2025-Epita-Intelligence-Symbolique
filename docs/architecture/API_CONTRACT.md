# API Contract Testing

## Overview

The OpenAPI contract test (`tests/integration/api/test_openapi_contract.py`) protects the API against silent drift: the four removal tests catch a breaking change, and `test_snapshot_is_what_the_code_gives` requires the committed snapshot to be, in full, the document the served app gives.

## Snapshot File

`api/openapi.snapshot.json` — committed, deterministic OpenAPI spec generated from `api.main:app` with sorted paths and schemas. The old snapshot's unprefixed `/jtms/...` paths belonged only to a test-side replica; the served paths are `/api/v1/jtms/...`.

## How It Works

1. Test imports the served `api.main:app` and uses `TestClient` without starting the JVM
2. Fetches `/openapi.json` from that app (no duplicate router list)
3. Diffs against `api/openapi.snapshot.json`
4. The four removal tests **fail on**: removed paths, removed HTTP methods, removed/changed required parameters, removed required request body fields; they **allow** new endpoints, new methods, new optional params, new schemas
5. `test_snapshot_is_what_the_code_gives` (#3533, row 364) **fails on any difference at all** between the snapshot and the schema the served app gives — a changed type, a new required field or a renamed schema, a description that moved: additions included. Its message lists the places as JSON pointers (`/paths/~1api~1v1~…/post/summary`, RFC 6901) and names the regeneration command. An addition that is wanted therefore comes with the snapshot written again, in the same pull request. `test_the_same_comparison_reddens_on_one_planted_difference` is its non-vacuity witness on the real documents: the same comparison, the real snapshot with one field changed, must name that field.

The exact comparison is defined in `scripts/api/regenerate_openapi_snapshot.py` (`normalise`, `snapshot_differences`, `assert_snapshot_is_current`), the same module that writes the file: the writer and the test cannot disagree on what the snapshot should hold. Its helpers are unit-tested in `tests/unit/scripts/test_openapi_snapshot_differences_364.py`.

Measured on `main` `829822b21` (29/12): 48 paths, 93 schemas, 0 difference, the same document on 5 hash seeds and under both the seat's fastapi 0.135.2 / pydantic 2.13.4 / starlette 1.0.0 and the gate's 0.141.1 / 2.13.5 / 1.6.0 (conda-lock).

## When to Regenerate

Run the regeneration script when you **intentionally** change the API:

```bash
python scripts/api/regenerate_openapi_snapshot.py
git add api/openapi.snapshot.json
```

Typical triggers:
- Added a new endpoint
- Removed a deprecated endpoint
- Changed parameter names/types
- Added/removed request body fields

## CI Integration

The contract test runs in CI as part of `pytest tests/integration/api/`. If it fails, either:
1. The change was unintentional — fix the code
2. The change was intentional — regenerate the snapshot and commit it

## Architecture

```
api/openapi.snapshot.json          ← committed baseline
scripts/api/regenerate_openapi_snapshot.py  ← regeneration tool, and what "current" means
tests/integration/api/test_openapi_contract.py  ← 8 contract tests (4 on removals, 1 on additions, 1 smoke, 2 exact)
tests/unit/scripts/test_openapi_snapshot_differences_364.py  ← planted differences for the exact helpers
```
