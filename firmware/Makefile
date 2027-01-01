# Native build of the firmware core (no ESP32 needed): unit tests and the conformance CLI.
CXX ?= g++
# -ffp-contract=off: no fused multiply-adds, whatever the compiler's default, so the core's
# times round exactly as the Hub's (tests/conformance/test_orchestrator_lite.py).
CXXFLAGS ?= -std=c++17 -O2 -Wall -Wextra -Werror -ffp-contract=off
# Every native build runs under AddressSanitizer and UndefinedBehaviorSanitizer: a memory
# error or undefined behaviour in the core stops the test that hit it (SANITIZE= to build
# without them).
SANITIZE ?= -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer
override CXXFLAGS += $(SANITIZE)
CORE := lib/duet_core/src
SRCS := $(addprefix $(CORE)/,duet_protocol.cpp duet_instruments.cpp duet_bottles.cpp duet_carriage_plan.cpp duet_carriage_striker.cpp duet_player.cpp duet_panel.cpp duet_json.cpp duet_settings.cpp duet_piano.cpp duet_midi.cpp duet_plan.cpp duet_orchestrator_lite.cpp duet_xylophone_demo.cpp duet_fft.cpp duet_hearing.cpp)
INC := -I$(CORE)

.PHONY: test clean qemu-image device instruments fuzz coverage
test: build/test_core build/duet_core_cli build/duet_device build/duet_device_basic build/duet_device_piano build/duet_device_bottles build/fuzz_core
	./build/test_core
	./build/fuzz_core $(FUZZ_CASES)
	./build/fuzz_core $(wildcard test/native/fuzz-regressions/*)

# The untrusted inputs, mutated, under the sanitizers (test/native/fuzz_core.cpp): a fixed,
# seeded number of cases in make test, or libFuzzer for as long as wanted (make fuzz,
# needs clang; FUZZ_SECONDS, default 60). Every input libFuzzer once crashed on is kept in
# test/native/fuzz-regressions/ and replayed by make test.
FUZZ_CASES ?= 2000
FUZZ_SECONDS ?= 60
build/fuzz_core: test/native/fuzz_core.cpp src/rig.h src/rig_instrument.h $(SRCS) $(wildcard $(CORE)/*.hpp) Makefile
	@mkdir -p build
	$(CXX) $(CXXFLAGS) $(INC) -Isrc -o $@ test/native/fuzz_core.cpp $(SRCS)

# Which lines of the core its own tests and the fuzzer run (gcov, read by gcovr): a summary
# here, the details in build/coverage/index.html. Built apart from the sanitized binaries.
GCOVR ?= ../.venv/bin/gcovr
coverage:
	@rm -rf build/coverage && mkdir -p build/coverage
	$(CXX) -std=c++17 -O0 -ffp-contract=off --coverage $(INC) -Isrc -o build/coverage/test_core test/native/test_core.cpp $(SRCS)
	$(CXX) -std=c++17 -O0 -ffp-contract=off --coverage $(INC) -Isrc -o build/coverage/fuzz_core test/native/fuzz_core.cpp $(SRCS)
	cd build/coverage && ./test_core && ./fuzz_core 500
	$(GCOVR) --root . --filter 'lib/duet_core/src/' --object-directory build/coverage \
		--print-summary --html-details build/coverage/index.html --txt build/coverage/summary.txt
	@grep -E '^lib.*%' build/coverage/summary.txt | sort -k4 -n | head -6

fuzz:
	@mkdir -p build/fuzz-corpus
	clang++ -std=c++17 -O1 -g -ffp-contract=off -fsanitize=fuzzer,address,undefined -DDUET_LIBFUZZER $(INC) -Isrc \
		-o build/fuzz_libfuzzer test/native/fuzz_core.cpp $(SRCS)
	./build/fuzz_libfuzzer -max_total_time=$(FUZZ_SECONDS) -max_len=4096 build/fuzz-corpus

build/test_core: test/native/test_core.cpp src/rig.h src/rig_instrument.h $(SRCS) $(wildcard $(CORE)/*.hpp) Makefile
	@mkdir -p build
	$(CXX) $(CXXFLAGS) $(INC) -Isrc -o $@ test/native/test_core.cpp $(SRCS)

build/duet_core_cli: test/native/duet_core_cli.cpp src/rig.h src/rig_instrument.h $(SRCS) $(wildcard $(CORE)/*.hpp) Makefile
	@mkdir -p build
	$(CXX) $(CXXFLAGS) $(INC) -Isrc -o $@ test/native/duet_core_cli.cpp $(SRCS)

# A 4 MB flash image of the QEMU build (env:qemu) for Espressif's ESP32 emulator.
PIO ?= pio
ESPTOOL ?= $(HOME)/.platformio/packages/tool-esptool/esptool
BOOT_APP0 ?= $(HOME)/.platformio/packages/framework-arduinoespressif32/tools/partitions/boot_app0.bin
QEMU_BUILD := .pio/build/qemu

qemu-image:
	$(PIO) run -s -e qemu
	@mkdir -p build
	$(ESPTOOL) --chip esp32 merge-bin --pad-to-size 4MB -o build/qemu-flash.bin \
		0x1000 $(QEMU_BUILD)/bootloader.bin 0x8000 $(QEMU_BUILD)/partitions.bin \
		0xe000 $(BOOT_APP0) 0x10000 $(QEMU_BUILD)/firmware.bin

# The firmware as a Linux process, its serial link over TCP (host/duet_device.cpp).
device: build/duet_device build/duet_device_basic build/duet_device_piano build/duet_device_bottles

# Two builds, as a board can be built with or without the optional Orchestrator Lite, and
# the rig's two boards: the piano's (the SP805E's channels and strip: no carriage) and the
# bench's bottles (env:esp32-bench: its carriage's own speeds, its distance sensor, no microphone).
DEVICE_DEPS := Makefile host/duet_device.cpp host/http_server.hpp build/gen/web_assets.h boards/native/board.h boards/sp805e/piano.h src/rig.h src/identity.h src/rig_instrument.h src/rig_orchestrator.h $(SRCS) $(wildcard $(CORE)/*.hpp)
build/duet_device: $(DEVICE_DEPS)
	@mkdir -p build
	$(CXX) $(CXXFLAGS) $(INC) -Iboards/native -Isrc -Ibuild/gen -DDUET_MICROPHONE -DDUET_ORCHESTRATOR_LITE -o $@ host/duet_device.cpp $(SRCS)

build/duet_device_basic: $(DEVICE_DEPS)
	@mkdir -p build
	$(CXX) $(CXXFLAGS) $(INC) -Iboards/native -Isrc -Ibuild/gen -DDUET_MICROPHONE -o $@ host/duet_device.cpp $(SRCS)

build/duet_device_piano: $(DEVICE_DEPS)
	@mkdir -p build
	$(CXX) $(CXXFLAGS) $(INC) -Iboards/native -Isrc -Ibuild/gen -DDUET_NO_CARRIAGE -DDUET_MICROPHONE -o $@ host/duet_device.cpp $(SRCS)

build/duet_device_bottles: $(DEVICE_DEPS)
	@mkdir -p build
	$(CXX) $(CXXFLAGS) $(INC) -Iboards/native -Isrc -Ibuild/gen -DDUET_BENCH_CARRIAGE -DDUET_BOTTLE_SENSOR -o $@ host/duet_device.cpp $(SRCS)

# The web app, compiled into the firmware (tools/embed_web.py).
build/gen/web_assets.h: tools/embed_web.py $(wildcard web/*)
	python3 tools/embed_web.py web $@

# Orchestrator Lite's instruments, from the Hub's instrument files, read by the Hub's own
# loader (tools/embed_instruments.py). The header is committed, so building the firmware
# needs no Python packages; run this after changing an instrument file. make check
# fails while the header is out of date (tests/conformance/test_orchestrator_lite.py).
INSTRUMENTS := $(CORE)/duet_instrument_data.hpp
instruments:
	../.venv/bin/python tools/embed_instruments.py ../src/duet/instruments/profiles $(INSTRUMENTS)

clean:
	rm -rf build
