## 1. Test scaffolding (pr-tests)

- [x] 1.1 Add to `tests/builders.py` or a new `tests/shapes.py` the Python reference of each transform over plain row mappings: intervals → changes (with and without stops), changes → day level (with and without a stopped field), changes → intervals (with carried fields), each following `specs/source-transforms` word for word, including `as_of` visibility, zero-length intervals and the stop that closes nothing. Verify: the helpers reproduce the hand-written rows of the focused scenarios (gap, adjacent, opened and stopped on one day).
- [x] 1.2 Add to `tests/stores.py` a helper that loads row mappings as a DuckDB table and saves a plain dataset over it in a store (an ingested table's stand-in), and one that derives the fixture's line history as intervals. Verify: a dataset saved by the helper is readable through `Runner`.

## 2. Failing tests per capability (pr-tests)

- [x] 2.1 `tests/test_read_dataset.py`: every scenario of `specs/slayer-source` "Dataset reader", and that `open_store`, `Runner` and `read_dataset` import from `metric_trees.source`. Verify: they collect and fail for missing behaviour only.
- [x] 2.2 `tests/test_transforms.py`: every scenario of `specs/source-transforms`, one test per scenario, the fixture scenarios against the references of 1.1. Include the empty source for each of the three kinds, tied rows at day level and into intervals, both null-level scenarios, the three `recorded_at` scenarios, the round trip and the ledger through a transformed source with and without `as_of`. Verify: they collect and fail for missing behaviour only.
- [x] 2.3 `tests/test_scaffold.py`: the new scenarios of `specs/slayer-source` "Scaffold" (transforms written first, each refusal, the store unchanged after each refusal). `tests/test_cli.py`: "Scaffold with transforms" and "Skill names every transform". Verify: the existing scaffold and command-line tests still pass and the new ones fail.

## 3. Reader (pr-implement)

- [x] 3.1 `source/run.py`: `read_dataset` as `specs/slayer-source` "Dataset reader" says, on `open_store` and `Runner`, with the field-reading helper of `source/checks.py` shared (design.md decision 17). Export `open_store`, `Runner` and `read_dataset` from `source/__init__.py`. Verify: 2.1 passes.

## 4. Transforms (pr-implement)

- [x] 4.1 `source/transforms.py`: the three entry models as a union discriminated by `kind`, each giving its output fields; the stage builders of design.md "Stages" (the day-level stages shared by two kinds, carried fields kept through them); one exported function per kind. Verify: the transform scenarios of 2.2 that need no contract dataset pass.
- [x] 4.2 `source/scaffold.py`: `SourceMapping.transforms`, the validation of `specs/slayer-source` "Scaffold" before any write, transforms written in list order before the contract datasets, every written name returned. Verify: 2.3's scaffold tests and the rest of 2.2 pass, and "Fixture store is scaffold output" still passes.
- [x] 4.3 `source/cli.py`: `scaffold` prints every name returned. Verify: 2.3's command-line test passes.

## 5. Skill and docs (pr-implement)

- [x] 5.1 `skills/map-source/SKILL.md`: a section on when each transform applies and what it expects of its source, and a `transforms` entry in the mapping example, as `specs/slayer-source` "Mapping skill" says. Verify: both skill scenarios pass.
- [x] 5.2 `README.md` and `docs/design.md`: a short section on `read_dataset` and the transforms. Verify: both name the three kinds and `read_dataset`, and no source-specific name appears.

## 6. Verification (pr-implement)

- [x] 6.1 Run the tests in the flow's local scope, `uv run ruff check src tests examples` and the type check. Verify: all pass with no new warnings, and `git status` shows no change under `examples/saas/store/` or `tests/golden/`.
