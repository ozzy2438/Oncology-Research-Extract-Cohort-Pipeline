.PHONY: install run test clean

install:
	pip install -r requirements.txt

run:
	python oncoextract_pipeline.py

test:
	pytest tests/ -v

clean:
	find data/raw -name "*.json" -delete 2>/dev/null || true
	find data/staging -name "*.duckdb" -delete 2>/dev/null || true
	rm -f data/extract/*.csv data/extract/*.json \
	      data/extract/*.sql data/extract/*.png data/extract/*.md
