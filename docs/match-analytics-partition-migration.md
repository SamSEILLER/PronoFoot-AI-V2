# Migration match-analytics — Option C
Date: 2026-12-01

## Architecture implemented
- Partition by season and competition.
- Chunks capped at 50 matches, with a target max JSON payload of 450,000 bytes (single match payload can exceed target).
- Manifest: `data/processed/match-analytics-manifest.json`.
- Partition root: `data/processed/match-analytics/<season>/<competition>/chunk-NNN.json`.
- The legacy aggregate `data/processed/match-analytics.json` is no longer generated or published; the manifest and partitions are the only analytics source.
- Each chunk contains schema_version, competition id/name, season, team summaries (recent match IDs filtered to the partition), and match records.
- Manifest records partition season/competition, paths, match counts and file sizes.

## Consumer and publication links verified
1. Producer: `src/pronofoot/match_analytics.py` now writes partitions and manifest.
2. Orchestrator: `src/pronofoot/cli.py` collects analytics in memory and writes partitions/manifest only.
3. Historical workflow: `.github/workflows/pitchapi-historical.yml` stages only the manifest and partition directory.
4. Public publication: `.github/workflows/publish-site-status.yml` copies manifest and chunk directory into the interface repository and stages them for publication; the aggregate JSON copy/stage is removed.
5. Frontend consumer: `PronoFoot-AI-interface/scripts/display/matches.js` loads manifest/chunks and reconstructs the in-memory shape used by the existing renderer. No monolithic fallback remains; partition-load failures are logged and analytics return unavailable.
6. Existing renderer index continues consuming the normalized `competitions` shape; statistics and Tirs accordion remain connected.

## Migration safety
- Manifest and partitions are the sole analytics data source.
- Frontend fails gracefully when partition data is unavailable.
- No analytics records are intentionally deleted; chunks are rebuilt from current aggregate on each collection.
- Stale chunk directory is removed before rebuild to avoid orphan chunk files.

## Verification limitations
- Changes are committed to GitHub, but this environment cannot execute the private repository's pytest suite or browser tests directly.
- A pytest test was added to verify 51 matches split into 50+1, manifest counts, season data, and no loss/duplication in reconstructed match IDs.
- GitHub Actions tests are expected to run on push; final validation requires checking the Actions run.
- Browser validation remains required after publication.
