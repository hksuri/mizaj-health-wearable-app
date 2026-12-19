.PHONY: install lint test synth dev api web eval eval-run eval-report ingest ingest-auth ingest-backfill ingest-sync ingest-build

export PATH := $(HOME)/.local/bin:$(PATH)

install:
	uv sync --all-packages --group dev
	cd apps/web && pnpm install

lint:
	uv run ruff check apps packages tests scripts
	uv run ruff format --check apps packages tests scripts
	uv run pyright
	cd apps/web && pnpm exec next typegen && pnpm exec tsc --noEmit
	cd apps/web && pnpm exec eslint . --max-warnings 0

test:
	uv run pytest -q

synth:
	uv run python scripts/make_synthetic_data.py
	uv run python -c "from mizaj.data.gold_build import build_gold; print(build_gold())"

dev:
	@echo "Start api and web with: make api (terminal 1) and make web (terminal 2)"
	@echo "Or: docker compose up"

api:
	uv run uvicorn mizaj.main:app --app-dir apps/api/src --host 127.0.0.1 --port 8000 --reload

web:
	cd apps/web && pnpm dev

ingest-auth:
	uv run ingest auth

ingest-backfill:
	@test -n "$(SINCE)" || (echo "Usage: make ingest-backfill SINCE=YYYY-MM-DD" && exit 1)
	uv run ingest backfill --since $(SINCE)

ingest-sync:
	uv run ingest sync

ingest-build:
	uv run ingest build

ingest: ingest-sync

eval:
	@echo "eval targets land in phase 2/3"

eval-run:
	@echo "TODO: phase 2"

eval-report:
	@echo "TODO: phase 3"
