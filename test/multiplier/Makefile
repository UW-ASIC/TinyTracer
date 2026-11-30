SIM ?= verilator
TOPLEVEL_LANG = verilog
SRC_DIR := $(abspath ../../src)

VERILOG_SOURCES = $(SRC_DIR)/tinytracer_pkg.sv
VERILOG_SOURCES += $(SRC_DIR)/tinytracer_if.sv
VERILOG_SOURCES += $(SRC_DIR)/exu/functional_units/multiplier.sv
VERILOG_SOURCES += $(CURDIR)/tb_multiplier.sv

TOPLEVEL = tb_multiplier
MODULE = test_multiplier
EXTRA_ARGS += --timing -Wno-fatal

include $(shell cocotb-config --makefiles)/Makefile.sim
