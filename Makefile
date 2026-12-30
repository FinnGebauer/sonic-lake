.PHONY: setup ingest-musicdb ingest-lb ingest-lb-inc crawl previews dbt insights ppr item2vec clap eval recommend label-radar cph-tours test lint gen-types build-ui build-desktop install-desktop

setup:
	uv sync --extra ml

ingest-musicdb:
	uv run python pipelines/ingest_musicdb.py --sheets-json /tmp/musicdb_sheets.json

ingest-lb:
	uv run python pipelines/ingest_listenbrainz.py --user Yndi_

ingest-lb-inc:
	uv run python pipelines/ingest_listenbrainz.py --user Yndi_ --incremental

crawl:
	uv run python pipelines/crawl_scene_graph.py

crawl-out-of-bubble:
	uv run python pipelines/crawl_out_of_bubble.py

previews:
	uv run python pipelines/enrich_previews.py

test:
	uv run pytest tests/ -v

lint:
	uv run ruff check backend/app tests/

gen-types:
	uv run python scripts/export_openapi.py

build-ui:
	PATH="/opt/homebrew/bin:$$PATH" npm --prefix frontend run typecheck && PATH="/opt/homebrew/bin:$$PATH" npm --prefix frontend run build

dbt:
	cd dbt && uv run dbt seed --profiles-dir . && uv run dbt run --profiles-dir . && uv run dbt test --profiles-dir .

insights:
	uv run python pipelines/report_insights.py

ppr:
	uv run python ml/graph_ppr.py

item2vec:
	uv run python ml/train_item2vec.py

clap:
	uv run python ml/embed_clap.py --limit 2500

eval:
	uv run python ml/eval.py

recommend:
	uv run python ml/ranker.py recommend --era backlog --brand-new-artists --top 15

forgotten-playlist:
	uv run python pipelines/refresh_forgotten_playlist.py --smart-sunday --mode top --albums 10

label-radar:
	uv run python pipelines/crawl_label_radar.py

cph-tours:
	uv run python pipelines/crawl_copenhagen_tours.py

export-static:
	uv run python pipelines/export_static.py

dev-api:
	uv run uvicorn app.main:app --app-dir backend --reload --port 8000

dev-ui:
	cd frontend && PATH="/opt/homebrew/bin:$$PATH" npm run dev

install-app:
	uv run python scripts/install_mac_app.py

build-desktop: build-ui
	PATH="/opt/homebrew/bin:$$HOME/.cargo/bin:$$PATH" ./frontend/node_modules/.bin/tauri build --bundles app

install-desktop: build-desktop
	rm -rf "$$HOME/Applications/Sonic Lake.app"
	cp -R "src-tauri/target/release/bundle/macos/Sonic Lake.app" "$$HOME/Applications/Sonic Lake.app"
	@echo "✓ Installed native Sonic Lake.app -> $$HOME/Applications/Sonic Lake.app"

stop:
	@if [ -f /tmp/sonic_lake.pid ]; then kill $$(cat /tmp/sonic_lake.pid) 2>/dev/null || true; rm -f /tmp/sonic_lake.pid; echo "Stopped Sonic Lake."; else echo "Not running."; fi
