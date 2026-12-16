.PHONY: check hooks format lint types test container-check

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

# End-to-end exercise of qidi/install.sh, update-watch.sh and
# qidi/uninstall.sh inside a container (fake systemd, fake Moonraker);
# the sanctioned way to run those scripts against a full layout.
container-check:
	bash container/run-checks.sh
