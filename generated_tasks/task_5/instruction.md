# Add alias command resolution for FuncParamType in src/click/types.py

**Category:** `cli_parsing`
**Target Modules:** `src/click/types.py`, `examples/complex/complex/commands/cmd_status.py`

## Overview

Support command alias lookup and option normalization targeting src/click/types.py, examples/complex/complex/commands/cmd_status.py (grounded in sibling_asymmetry at src/click/types.py:264).

## Requirements

### R1: Core CLI behavior

Add alias command resolution for FuncParamType in src/click/types.py: Support command alias lookup and option normalization targeting src/click/types.py, examples/complex/complex/commands/cmd_status.py (grounded in sibling_asymmetry at src/click/types.py:264). Behavior must be exposed cleanly through the Click CLI across src/click/types.py, examples/complex/complex/commands/cmd_status.py.

**Examples:**
- Invoking a Click command exercising `cli_parsing` exits with status code 0 and emits expected output.

**Edge Cases:**
- Empty or omitted optional input must fall back to documented defaults without raising an unhandled exception.

### R2: Input validation and deterministic output

Inputs supplied for `Add alias command resolution for FuncParamType in src/click/types.py` must be validated deterministically; valid arbitrary non-empty strings must not crash CLI invocation, and invalid inputs must produce a non-zero exit code with an error message.

**Examples:**
- Passing valid input produces deterministic stdout with exit code 0.
- Passing an invalid value produces exit code 2 and a clear usage/error message.

**Edge Cases:**
- Whitespace-only or special-character inputs must be handled safely without traceback.

### R3: Backward compatibility with existing Click commands

Existing Click commands, options, and help output that do not opt into the new feature must remain unchanged.

**Examples:**
- Invoking `--help` on a standard Click command continues to exit 0 and display standard usage.

**Edge Cases:**
- Commands with no parameters or nested subcommands continue to behave identically.
