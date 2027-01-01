.PHONY: dev test test-api test-browser lint build screenshots openapi assets benchmark reset-db expire backup restore

dev:
	./scripts/dev.sh

test: test-api test-browser

test-api:
	uv run pytest

test-browser:
	npm run test:e2e

lint:
	npm run lint

build:
	npm run build

screenshots:
	npm run screenshots

openapi:
	PYTHONPATH=backend uv run python scripts/export_openapi.py

assets:
	npm run assets

benchmark:
	npm run benchmark

reset-db:
	uv run python scripts/reset_db.py --yes

expire:
	uv run python scripts/expire_orders.py

backup:
	uv run python scripts/backup_db.py $(DEST)

restore:
	uv run python scripts/restore_db.py $(SOURCE) --yes
