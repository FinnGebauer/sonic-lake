.PHONY: setup ingest-musicdb ingest-lb ingest-lb-inc crawl previews dbt insights

setup:
	uv sync

ingest-musicdb:
	uv run python pipelines/ingest_musicdb.py --sheets-json /tmp/musicdb_sheets.json

ingest-lb:
	uv run python pipelines/ingest_listenbrainz.py --user Yndi_

ingest-lb-inc:
	uv run python pipelines/ingest_listenbrainz.py --user Yndi_ --incremental

crawl:
	uv run python pipelines/crawl_scene_graph.py

previews:
	uv run python pipelines/enrich_previews.py

dbt:
	cd dbt && uv run dbt seed --profiles-dir . && uv run dbt run --profiles-dir . && uv run dbt test --profiles-dir .

insights:
	uv run python pipelines/report_insights.py
