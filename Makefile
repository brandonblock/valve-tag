.PHONY: check hooks format lint types test

check: format lint types test

# Wire the repo-local pre-commit hook (refuses commits on main).
hooks:
	git config core.hooksPath .githooks

format:
	uv run ruff format --check --force-exclude .

lint:
	uv run ruff check --force-exclude .

types:
	uv run basedpyright

test:
	uv run pytest
