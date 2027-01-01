.PHONY: test demo benchmark rebuild
test:
	chmod +x namaktts bin/namaktts-*
	python3 test.py
demo:
	python3 namaktts.py examples/hello.txt demo.wav
benchmark:
	python3 benchmark.py
rebuild:
	bash compile.sh
