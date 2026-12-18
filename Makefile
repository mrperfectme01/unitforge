.PHONY: install lint test test-all evals run api docker tf-validate clean

install:            ## dev environment
	python -m pip install -r requirements-dev.txt && pre-commit install

lint:               ## ruff + mypy
	ruff check . && ruff format --check . && mypy unitforge

test:               ## fast tests
	python -m pytest -m "not slow" --cov=unitforge

test-all:           ## fast + end-to-end
	python -m pytest --cov=unitforge

evals:              ## pipeline + guardrail evals with regression gates
	UNITFORGE_OFFLINE=1 python evals/run_evals.py

run:                ## example PR, offline writer
	UNITFORGE_OFFLINE=1 python -m unitforge run --repo examples/shop --diff examples/shop.diff

api:                ## local API on :8000
	uvicorn unitforge.api:app --reload --port 8000

docker:             ## API + sandbox images
	docker build -t unitforge-api . && docker build -f Dockerfile.sandbox -t unitforge-sandbox .

tf-validate:
	terraform -chdir=infra/terraform fmt -check -recursive && terraform -chdir=infra/terraform init -backend=false && terraform -chdir=infra/terraform validate

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage coverage.xml htmlcov
