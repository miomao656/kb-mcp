.PHONY: install test lint cov serve build clean

install:            ## install the CLI for the current user
	./install.sh

test:               ## run the suite
	uv run pytest

lint:               ## ruff
	uv run ruff check src tests

cov:                ## suite + coverage gate
	uv run pytest --cov=kb_scout --cov-report=term-missing --cov-fail-under=95

serve:              ## serve this checkout on :8117
	uv run kb-scout serve

build:              ## wheel + sdist into dist/
	uv build

clean:
	rm -rf dist build .pytest_cache .coverage
