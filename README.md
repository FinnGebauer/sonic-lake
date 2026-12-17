# Sonic Lake

Local-first **Personal Music Intelligence Platform** built on Apple Silicon:
- **Data Warehouse:** DuckDB + `dbt-duckdb` (Bronze → Silver → Gold) combining 190k+ ListenBrainz listens (2014–2026), MusicDB AOTY rankings (2018–2026), 162 logged concerts, and a 3k–5k album external scene graph.
- **4-Tower Hybrid RecSys:** LAION-CLAP 512-D 3-track audio embeddings (M1 MPS) + MusicBrainz Producer/Member/Label Scene Graph PPR + Personal Session Item2Vec + 11D Audio & Tag TF-IDF, evaluated on a strict `<= 2024` vs. `2025–2026` temporal holdout.
- **Workbench:** FastAPI + React/Vite/Tailwind app with 30s audio previews, closed-loop triage/Spotify write-back, and one-click static GitHub Pages export.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full design document and phased roadmap.

## Quickstart (Phase 1)

```bash
uv sync
make ingest-musicdb
make ingest-lb
make dbt
make insights
```
