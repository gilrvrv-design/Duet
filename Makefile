.PHONY: install install-sheetsage check quick test lint format serve firmware qemu-test coverage

EXTRAS = --extra dev --extra llm --extra audio --extra api

install:  # exactly the versions in uv.lock; run `uv lock` after changing dependencies
	uv sync -q --frozen $(EXTRAS)

install-sheetsage:  # and SheetSage2, audio to MIDI (PyTorch for the CPU; docs/cli.md)
	uv sync -q --frozen $(EXTRAS) --extra sheetsage

lint:
	ruff check src tests tools firmware/tools
	ruff format --check src tests tools firmware/tools

format:
	ruff check --fix src tests tools firmware/tools
	ruff format src tests tools firmware/tools

# The tests run on every core (pytest-xdist): each has its own rig, server and ports. The
# ones that judge the rig's timing run afterwards on their own, where no other test takes
# the processor from the simulated rig.
test:
	pytest -n auto -m "not timing"
	pytest -m timing

# Before staging: everything but the C++ builds (the firmware lab and its sandbox).
quick: lint
	pytest -n auto -m "not builds and not timing"
	pytest -m "timing and not builds"

# Before main: everything.
check: lint test firmware

firmware:
	$(MAKE) -s -C firmware test

# HOST=0.0.0.0 lets rigs and phones on the network reach the server.
HOST ?= 127.0.0.1
serve:
	DUET_EXAMPLES=examples uvicorn --factory duet.studio.api:create_app --reload --host $(HOST)

# The full loop on the compiled ESP32 image in QEMU too (firmware/QEMU.md).
qemu-test:
	$(MAKE) -s -C firmware qemu-image
	pytest -q tests/test_firmware_loop.py -rs

# Which lines the tests run: the Hub (Python, pytest-cov) and the firmware core (gcov).
# Summaries here; the details in build/coverage/python/index.html and
# firmware/build/coverage/index.html.
coverage:
	pytest -q -n auto --cov=duet --cov-report=term:skip-covered --cov-report=html:build/coverage/python
	$(MAKE) -s -C firmware coverage
