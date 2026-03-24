.PHONY: install test sample run clean lint

install:
	pip install -e ".[dev]"

test:
	pytest tests/ -v

sample:
	moneymap run --sample

run:
	moneymap run

clean:
	rm -rf output/ deliverables/
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

lint:
	python -m py_compile moneymap/*.py
