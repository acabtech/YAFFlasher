PYTHON ?= python3
PKEXEC ?= pkexec

.PHONY: help setup info probe spi-probe i2c-scan test e2e clean

help:
	@echo "YAFFlasher targets:"
	@echo "  setup      bind spidev to the CH341 SPI master (needs root)"
	@echo "  info       dump CH341/sysfs diagnostics"
	@echo "  spi-probe  probe SPI NOR flash (JEDEC ID + status)"
	@echo "  i2c-scan   scan the CH341 I2C bus"
	@echo "  test       run the offline self-tests"
	@echo "  e2e        flash the 1 MiB release image on hardware (root)"
	@echo "  clean      remove caches"

setup:
	$(PKEXEC) bash scripts/setup_spidev.sh bind

info:
	bash scripts/ch341-info.sh

spi-probe:
	$(PKEXEC) $(PYTHON) -m yafflasher spi probe

i2c-scan:
	$(PKEXEC) $(PYTHON) -m yafflasher i2c scan

test:
	$(PYTHON) -m unittest discover -s tests -v

# Destructive on-hardware release test: probe, chip erase, flash + verify.
# Needs root/USB access and the local image under tests/assets/ (see
# CONTRIBUTING.md). Skips cleanly when the image or hardware is absent.
e2e:
	YAFFLASHER_E2E=1 $(PYTHON) -m unittest discover -s tests -p 'test_e2e_release.py' -v

clean:
	rm -rf .pytest_cache .mypy_cache build dist *.egg-info
	find . -type d -name __pycache__ -exec rm -rf {} +
