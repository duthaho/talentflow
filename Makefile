.PHONY: seed api-client landing-rules

seed:
	docker compose --profile tools run --rm --build seed

api-client:
	uv run python -m scripts.export_openapi web/openapi.json
	npm --prefix web run api:generate

landing-rules:
	uv run python -m scripts.landing_demo_rules

.PHONY: audit-verify
audit-verify:
	uv run python -m app.workers.audit_verify
