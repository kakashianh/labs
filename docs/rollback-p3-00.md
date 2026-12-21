# P3-00 — Rollback instructions

Rollback for the Ingolstadt migration is **git-level + config-level** because
the former Ben Thanh runtime database is hosted on a different machine and was
never present here (verified 2026-12-08: no PostGIS container/volume with GIS
data on this machine — the existing `protein3d_*` / `protein3d-ppi-deepfri_*`
Docker volumes belong to an unrelated earlier project and were not touched).

## 1. Revert the repository

```bash
git tag pre-p3-00-migration          # created before any P3-00 code change
git checkout pre-p3-00-migration     # or: git revert the P3-00 commits
```

Commits created by P3-00 (in order): `535fbf7` (plan rev 2), `adadfd6`
(infra/Neon compose), `41cdbd9` (GIS pipeline + import + docs).

## 2. Switch the database back

Two options, depending on where the "previous" state should run:

- **Ben Thanh machine (out of scope here):** on that machine, its own compose
  stack and volumes remain untouched; nothing in this repository was changed
  on that machine.
- **Neon:** the Neon database created by P3-00 contains only
  `ing-aoi-demo-01`. To return to a Ben Thanh database, point `DATABASE_URL`
  in `.env` at the Ben Thanh instance's connection string and restart
  `docker compose up -d backend`. The Ben Thanh import scripts
  (`scripts/gis/import_sample_to_postgis.sh` + `kan14_*.sql`) still exist in
  git history and in the deprecated `scripts/gis/` folder.

## 3. Stop / remove the Ingolstadt stack

```bash
docker compose stop backend redis     # containers only
docker compose down                   # removes containers; Neon data is untouched
```

Never run `docker compose down -v`, `docker volume prune` or
`docker volume rm` (safety gate #5 in the plan).

## 4. Retained evidence

| Item | Location |
| --- | --- |
| Plan + inventory findings | `.task/[P3-00] - Geographic Migration to Ingolstadt/plan.md` |
| AOI manifest (source URL, checksums, counts, extent) | `data/ingolstadt/processed/manifest.json` |
| Raw OSM snapshot + backend/frontend run logs | `build/ingolstadt/` (local, gitignored; regenerable) |
| Simulation run (demo) | Neon `simulation_runs` id `92735171-a609-4ca3-aa9f-fc356bfee471`, status `completed` |
| Backend container migrations log | `build/ingolstadt/backend-runtime.log` |
| Frontend tests (31/31 pass) | `build/ingolstadt/frontend-test.log` |

## 5. Deletion of the Neon project / data

Only after explicit user approval, via a separate task. Deleting the Neon
project is irreversible on the Neon side.
