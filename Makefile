.PHONY: help install dev up down restart logs migrate test lint format check

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-15s\033[0m %s\n", $$1, $$2}'

install: ## Install production dependencies
	pip install -e .

dev: ## Install dev dependencies
	pip install -e ".[dev]"

up: ## Start all services with Docker Compose
	docker compose up --build -d

down: ## Stop all services
	docker compose down

restart: ## Restart all services
	docker compose down && docker compose up --build -d

logs: ## Tail logs from all services
	docker compose logs -f

migrate: ## Run Alembic migrations
	alembic upgrade head

migration: ## Create a new migration (usage: make migration msg="description")
	alembic revision --autogenerate -m "$(msg)"

test: ## Run tests with coverage
	pytest tests/ -v --cov=app --cov-report=term-missing

lint: ## Run linter
	ruff check app/ tests/

format: ## Format code
	ruff format app/ tests/

check: ## Run all checks (lint + format check + type check)
	ruff check app/ tests/
	ruff format --check app/ tests/
	mypy app/
