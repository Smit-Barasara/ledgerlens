.PHONY: up down migrate seed setup test lint eval load

COMPOSE := docker compose --env-file .env.example

up:
	$(COMPOSE) up --build -d

down:
	$(COMPOSE) down

migrate:
	$(COMPOSE) exec api alembic upgrade head

seed:
	$(COMPOSE) exec api python -m app.scripts.seed

setup:
	$(COMPOSE) up --build -d
	$(COMPOSE) exec api alembic upgrade head
	$(COMPOSE) exec api python -m app.scripts.seed

test:
	$(COMPOSE) exec api pytest
	$(COMPOSE) exec frontend pnpm test --if-present

lint:
	$(COMPOSE) exec api ruff check .
	$(COMPOSE) exec api ruff format --check .
	$(COMPOSE) exec api mypy app
	$(COMPOSE) exec frontend pnpm lint
	$(COMPOSE) exec frontend pnpm typecheck

eval:
	$(COMPOSE) exec api python -m evals.run

load:
	k6 run load/k6.js
