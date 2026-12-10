PYTHON ?= python3

.PHONY: setup dev test eval faults test-browser
setup:
	$(PYTHON) -m pip install -r requirements.txt

dev:
	$(PYTHON) -m uvicorn marico.web:app --host 127.0.0.1 --port 8000 --no-access-log

test:
	$(PYTHON) -m unittest discover -s tests -v

eval:
	$(PYTHON) -m marico.evaluate $(EVAL_ARGS)

faults:
	$(PYTHON) -m unittest discover -s tests -p test_delivery.py -v

test-browser:
	node --test tests/test_speech.mjs
