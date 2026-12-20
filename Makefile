.PHONY: ops test build verify demo clean

ops:
	python3 -m factory ops

test:
	python3 -m unittest discover -s tests -v

build:
	python3 -m factory build recipes/basic.json -o out

verify: build
	python3 -m factory verify out/basic

demo:
	./ci/verify.sh

clean:
	rm -rf out
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	find . -name '*.pyc' -delete
