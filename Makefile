# memory-trace-tools: lint, unit tests, loop regression, figures, PPA report.
# Needs python3 (pytest, matplotlib), iverilog/vvp and verilator. `make synth` also needs yosys.
# On Windows use: make PY=python

PY ?= python3

.PHONY: all test quick unit lint synth mutants demo figures ppa-report clean
all: lint test

test: unit       ## unit tests, then the full loop regression (193 cases)
	$(PY) scripts/run_tests.py

quick: unit      ## unit tests, then a short loop regression (72 cases)
	$(PY) scripts/run_tests.py --quick

unit:            ## pytest: file forms, traced memory, player model, statistics, command line
	$(PY) -m pytest -q

lint:            ## Verilator -Wall on every module over parameter corners
	$(PY) scripts/lint.py

synth:           ## Yosys: every PPA configuration elaborates and maps
	$(PY) scripts/synth_check.py

mutants:         ## plant bugs in the RTL and confirm that the quick regression fails
	$(PY) scripts/mutation_check.py

demo:            ## write the three demo traces to build/demo and print their statistics
	$(PY) -m memtrace demo --out build/demo

figures:
	$(PY) scripts/make_figures.py

ppa-report:      ## README table and docs/img/ppa.png from ppa/results/*.csv
	$(PY) scripts/ppa_report.py

clean:
	rm -rf build
