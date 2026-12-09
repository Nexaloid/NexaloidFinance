# NexaloidFinance

The **finance-domain repository** of Nexaloid. General capability (segmentation core, generic
dictionary factory, generic entity model) stays in `Nexaloid` / `NexaloidData` / `NexaloidBMES`;
this repository holds only finance-specific source data, annotations, artifacts and tools.

The dependency direction is one-way: this repository depends on the generic ones, never the reverse.

**English** · [中文](README.zh-CN.md)

## Entity model weights

`data/tasks/entity_finance/entity_finance_perceptron.json` is a 40 MB trained weight file and is not
in version control. It is produced by the generic trainer in `NexaloidBMES` from this repository's
annotated corpus and published as
[model-v2026.1202.6](https://github.com/Nexaloid/NexaloidFinance/releases/tag/model-v2026.1202.6).

Fetch it before running the quality gate or packaging:

```console
python tools/fetch_model.py            # latest
python tools/fetch_model.py --version 2026.1202.6
```

The script verifies the SHA-256 attached to the release.

## Layout

```text
data/
  sources/        dictionary sources, corpus provenance, licence notes
  reviewed/       hand-reviewed finance word lists (extra / expansion / score floors)
  tasks/
    entity_llm/   finance entity annotations (5 sets: frozen news, two CLS batches, pilot, batch 2)
    entity_finance/   finance entity model JSON, training manifest, anchors
    candidates/   CLS corpus candidates (unknown strings and scores)
    reports/      finance experiments, candidate discovery, pre-annotation feasibility, downstream checks
  releases/
    domain_dicts/ finance.tsv and audit/rejects (generated, gitignored, SHA in manifest)
    bmes-finance/ entity_bmes_finance.nxbmes (generated, gitignored, SHA in manifest)
tools/            finance-specific scripts
manifests/        dependency versions, migration record, release matrix
docs/             migration and decision documents
```

## Dependencies

| dependency | used for | default | override |
|---|---|---|---|
| `Nexaloid` | segmentation core and Python binding | `../Nexaloid` | `NEXALOID_CORE_DIR` |
| `NexaloidData` | THUOCL/Sogou sources and the base dictionary | `../NexaloidData` | — |
| `NexaloidBMES` | generic trainer / exporter / evaluation tools | `../NexaloidBMES` | `NEXALOID_BMES_DIR` |

`tools/_bmes.py` resolves these paths; a missing dependency is an error, never an implicit fallback.

## Build and verify

```powershell
cd NexaloidFinance

# 1. rebuild the finance dictionary (2,494 terms)
python tools/build_finance_dict.py
python tools/check_finance_release.py

# 2. prepare training data (the generic trainer lives in NexaloidBMES)
python tools/prepare_finance_bmes_augmentation.py `
  --labels data/tasks/entity_llm/finance_news_labels.jsonl `
  --labels data/tasks/entity_llm/cls_archive_labels.jsonl `
  --labels data/tasks/entity_llm/cls_full_labels.jsonl `
  --labels data/tasks/entity_llm/pilot_reviewed_labels.jsonl `
  --labels data/tasks/entity_llm/batch2_reviewed_labels.jsonl `
  --anchors data/tasks/entity_finance/entity_finance_anchors.jsonl `
  --anchor-repeat 20 --out-dir <build-dir>

# 3. train and export (generic tools, in NexaloidBMES)
python ..\NexaloidBMES\tools\train_entity_llm_perceptron.py --data-dir <build-dir> --out <model.json> ...
python ..\NexaloidBMES\tools\export_nxbmes.py --model <model.json> --out data\releases\bmes-finance\... --manifest ...

# 4. finance quality gate
python tools/check_finance_entity_quality.py --model ... --cases ... --artifact ... --plugin ...
```

## Current release

| item | value |
|---|---|
| release bundle | `2026.12.05`, plugin ABI 4, `nxbmes.v3`, requires core `>=2.0,<3` |
| finance dictionary | 2,494 terms, SHA `d187c915…` |
| finance entity model | v9, JSON SHA `105ab587…` |
| entity artifact | SHA `8cf4e7a6…`, 823,595 features, proposal gate 65,536 pairs |

## Runtime prerequisites

The entity artifact contains only the model; running it needs a matching entity CandidateProvider
plugin:

- the v9 artifact's proposal gate is 65,536 pairs (1,034 pairs / 25,937 triples), so the plugin must
  be built **after 2026-11-25 (`Nexaloid` commit `3c167da`)**. Older plugins are fixed at 256 pairs
  and fail to load with `plugin error`;
- the released `Nexaloid` 0.1.34 and earlier embed the July plugin and cannot load a v9 artifact;
  `Nexaloid` 2026.1209.0 (runtime 2.4.0) and later embed the fixed plugin;
- locally, `python tools/build_entity_plugin.py` builds a host-platform plugin from the
  `NexaloidBMES` sources.

`domainkit.loader` verifies every file hash in `release.json`, the artifact magic (`NXBMES01`),
`compat.artifact_format` and `compat.core` (the source `dev` version is skipped), plus
`artifact_sha256` in the artifact manifest. A plugin load failure reports the proposal-gate size and
the minimum plugin version.

## Licence

- THUOCL: MIT.
- Sogou dictionary: source licence unknown, internal use only.
- Cailianshe historical corpus: internal data, not redistributed.
- Per-source provenance and hashes: `data/sources/` and
  `data/releases/domain_dicts/finance.manifest.json`.

## Releases

Releasing is automatic: push a `vX.Y.Z` tag (or run the `Release` workflow manually) and CI builds,
runs the gates, commits release metadata, creates the GitHub Release and verifies the assets.
`tools/publish.py` remains as a local fallback.

```powershell
git tag v2026.12.01 && git push origin v2026.12.01     # triggers the release (tag = release date)
python tools/validate_repo.py                          # local validation
```

Artifacts: `releases/<version>/`, `releases/index.json`, `releases/nexaloid-finance-<version>.zip`.

Consumers:

- Python: `runtime/loader.py` (forwards to `domainkit.loader`) verifies every file's SHA-256 before
  loading the tokenizer;
- downstream: `FINOWTH_NEXALOID_FINANCE_RELEASE=<release dir>`; the service reads `release.json` and
  verifies it;
- CI: `.github/workflows/ci.yml` validates the configuration and release manifest.
