.PHONY: test lint format typecheck deploy

test:
	docker compose -f docker-compose.test.yml up --abort-on-container-exit --exit-code-from test-runner; status=$$?; \
	docker compose -f docker-compose.test.yml down -v; \
	exit $$status

lint:
	uv run ruff check src/ tests/

format:
	uv run ruff format src/ tests/

typecheck:
	uv run pyright src/

deploy:
	gh workflow run deploy.yml
