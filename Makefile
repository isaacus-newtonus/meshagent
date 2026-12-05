PYTHON ?= python

.PHONY: test check build

test:
	$(PYTHON) -m pytest -q

check:
	$(PYTHON) -m compileall -q mesh_agent scripts tests
	$(PYTHON) -m pytest -q
	$(PYTHON) -m pip check

build:
	$(PYTHON) -m build
