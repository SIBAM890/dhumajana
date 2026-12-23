FQBN ?= esp32:esp32:esp32:PartitionScheme=huge_app
PORT ?= /dev/ttyUSB0
BAUD ?= 115200
FIRMWARE_DIR ?= firmware/strataguard
SURFACE_DIR ?= surface
PYTHON ?= python3
ARDUINO_CLI ?= $(shell command -v arduino-cli || echo $(HOME)/.local/bin/arduino-cli)

.PHONY: compile flash monitor test serve scan clean help

help:
	@echo "Dhumajana (StrataGuard + Blind-Visor) Build & Operations"
	@echo "  make compile   Compile ESP32 firmware with arduino-cli"
	@echo "  make flash     Compile and upload firmware to $(PORT)"
	@echo "  make monitor   Open serial monitor on $(PORT) at $(BAUD) baud"
	@echo "  make test      Run surface unit and protocol tests via pytest"
	@echo "  make serve     Start FastAPI surface station on 0.0.0.0:8000"
	@echo "  make scan      Run BLE 28-byte beacon scanner"
	@echo "  make clean     Remove build and cache artifacts"

compile:
	$(ARDUINO_CLI) compile --fqbn $(FQBN) $(FIRMWARE_DIR)

flash: compile
	$(ARDUINO_CLI) upload -p $(PORT) --fqbn $(FQBN) $(FIRMWARE_DIR)

monitor:
	$(ARDUINO_CLI) monitor -p $(PORT) -c baudrate=$(BAUD)

test:
	pytest $(SURFACE_DIR)/tests -v

serve:
	cd $(SURFACE_DIR) && uvicorn strataguard_surface.server:app --host 0.0.0.0 --port 8000

scan:
	cd $(SURFACE_DIR) && $(PYTHON) -m strataguard_surface.ble_scanner

clean:
	rm -rf $(FIRMWARE_DIR)/build
	rm -rf $(SURFACE_DIR)/.pytest_cache $(SURFACE_DIR)/**/__pycache__
