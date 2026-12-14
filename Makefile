PYTHON := .venv/Scripts/python.exe
FOLDER ?= tests/golden

.PHONY: run test migrate eval-ocr

run:
	$(PYTHON) -m uvicorn app.main:app --host 0.0.0.0 --port 8090 --reload

migrate:
	$(PYTHON) -m alembic upgrade head

test:
	$(PYTHON) -m pytest

eval-ocr:
	$(PYTHON) -m app.ocr.eval --folder $(FOLDER)
