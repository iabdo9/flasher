PYINSTALLER := $(shell [ -f .venv/bin/pyinstaller ] && echo .venv/bin/pyinstaller || echo pyinstaller)

.PHONY: build clean venv

venv:
	python3 -m venv .venv
	.venv/bin/pip install pyinstaller --quiet

build: venv
	$(PYINSTALLER) flasher.spec --distpath dist --workpath build --noconfirm
	@echo ""
	@echo "✅  Executable ready: dist/flasher"
	@echo "    Run it with:  sudo ./dist/flasher   (sudo required for dd)"

clean:
	rm -rf build dist __pycache__ flasher/__pycache__ *.egg-info
