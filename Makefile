.PHONY: install install-sheetsage check quick changed precheck test lint format serve firmware qemu-test coverage coverage-tests timing-tests coverage-report changed-tests changed-timing

EXTRAS = --extra dev --extra llm --extra audio --extra api --extra pitch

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

# The tests run on every core (pytest-xdist): each has its own rig, server and ports; a core
# that is done takes tests still waiting from the others (worksteal), so a long test left
# for last does not hold the run with the other cores idle. The ones that judge the rig's
# timing run afterwards on their own, where no other test takes the processor from the
# simulated rig.
CORES = -n auto --dist worksteal
test:
	pytest $(CORES) -m "not timing"
	pytest -m timing

# Before staging: everything but the C++ builds (the firmware lab and its sandbox).
quick: lint
	pytest $(CORES) -m "not builds and not timing"
	pytest -m "timing and not builds"

# While working, and as the staging gate: lint and the tests the change can affect
# (tools/changed_tests.py) but the C++ builds, against BASE (what staging runs; all of
# them when BASE is not a known commit), the SHARD ("i/n") of them for runners side by
# side: on every core (changed-tests), then those that judge timing alone (changed-timing),
# which the gate runs on a runner of their own. Exit 5 is pytest's "no test selected", not
# a failure.
BASE ?= origin/staging
SHARD ?= 0/1
picked = T="$$(python tools/changed_tests.py "$(BASE)" $(1))" || exit 1; \
	echo "$$T" | tr '\n' ' '; echo; if [ -z "$$T" ]; then echo "no test picked"; exit 0; fi
changed: lint changed-tests changed-timing

changed-tests:
	@$(call picked,--shard $(SHARD)); pytest $(CORES) -m "not builds and not timing" $$T || [ $$? = 5 ]

changed-timing:
	@$(call picked,--shard $(SHARD)); pytest -m "timing and not builds" $$T || [ $$? = 5 ]

# Before pushing to staging, in about a minute: lint, and the changed test files and
# those named after a changed Hub file, but those that drive a browser or judge timing
# (tools/changed_tests.py --named). The staging gate is the real check.
precheck: lint
	@$(call picked,--named); pytest $(CORES) -m "not builds and not timing" $$T || [ $$? = 5 ]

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
coverage: coverage-tests timing-tests coverage-report
	$(MAKE) -s -C firmware coverage

# The Hub's tests, measured, or the SHARD ("i/n") of them for runners side by side, each
# leaving its measure in .coverage (CI combines theirs), but those that judge real-time
# timing: they run alone and not measured (timing-tests; CI gives them a runner of their
# own), as measuring slows the Hub and the rig by milliseconds. Each test's time goes to
# build/test-times.xml (tools/test_times.py).
coverage-tests:
	@T="$$(python tools/changed_tests.py --all --shard $(SHARD))" || exit 1; echo "$$T" | tr '\n' ' '; echo; \
	pytest -q $(CORES) -m "not timing" --cov=duet --cov-report= \
		--junitxml=build/test-times.xml -o junit_family=xunit1 $$T

timing-tests:
	pytest -q -m timing

# What the measured tests ran, from .coverage.
coverage-report:
	coverage report --skip-covered
	coverage html -q -d build/coverage/python
