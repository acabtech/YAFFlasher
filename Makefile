PYTHON ?= python3
PKEXEC ?= pkexec

.PHONY: help setup info probe spi-probe i2c-scan test clean

help:
	@echo "YAFFlasher targets:"
	@echo "  setup      bind spidev to the CH341 SPI master (needs root)"
	@echo "  info       dump CH341/sysfs diagnostics"
	@echo "  spi-probe  probe SPI NOR flash (JEDEC ID + status)"
	@echo "  i2c-scan   scan the CH341 I2C bus"
	@echo "  test       run the offline self-tests"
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

clean:
	rm -rf .pytest_cache .mypy_cache build dist *.egg-info
	find . -type d -name __pycache__ -exec rm -rf {} +
