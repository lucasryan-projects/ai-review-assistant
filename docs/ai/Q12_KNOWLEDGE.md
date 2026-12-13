# Q12 interpretation knowledge

The [Q12 knowledge package](../../backend/app/ai/knowledge/) provides curated item meanings, relevance topics and group-level interpretation rules to the [Review Assistant](REVIEW_ASSISTANT.md#q12-interpretation). It ships a [reviewed JSON release](../../backend/app/ai/knowledge/q12_interpretation.v1.json) alongside the Python modules. The release records source-section provenance. Runtime loads the packaged asset through `importlib.resources`; keep the complete package when deploying.

## Loading and selection

`load_knowledge()` loads and validates the bundled asset on first use, then caches its immutable outcome for the worker lifetime. It checks schema and release identity, exact SHA-256 hashes, strict JSON structure and the 64 KiB size limit. Missing, invalid or mismatched resources yield a typed unavailable result. Recorded Q12 findings can still be delivered when guidance is unavailable.

The interpretation helper receives at most one topic, three item IDs and twelve references to actual request-local Q12 artifacts. The controller verifies current group scope and source membership. Guidance requires recorded retrieval or comparison results. The projection includes item meanings and required limits, with complete rules preserved within its 6,000-character bound. Guidance references identify this knowledge release. Corporate citations identify the retrieved source records.

## Review and updates

The reviewed release was curated for the class project. Its item meanings and discussion suggestions support aggregate interpretation. The rules exclude individual diagnoses, causal claims, unverified benchmarks and automatic prioritization.

For a reviewed update, curate the JSON, update release and content identities as applicable, and refresh the exact asset and source hashes in [`release.py`](../../backend/app/ai/knowledge/release.py). Run [`backend/tests/test_q12_knowledge.py`](../../backend/tests/test_q12_knowledge.py) with the backend pytest configuration to check release integrity and isolated loading. The comparison against the internal review guide runs when that guide is available. Restart workers after deployment. Changes to source material reach the application only through a reviewed resource update.
