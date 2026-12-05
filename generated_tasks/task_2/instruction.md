# Add shell completion metadata hook for _NumberParamTypeBase in src/click/types.py

**Category:** `shell_completion`
**Target Modules:** `src/click/types.py`, `examples/inout/inout.py`

## Overview

Emit typed completion candidates with descriptions targeting src/click/types.py, examples/inout/inout.py (grounded in sibling_asymmetry at src/click/types.py:593).

## Requirements

### R1: Core CLI behavior

Add shell completion metadata hook for _NumberParamTypeBase in src/click/types.py: Emit typed completion candidates with descriptions targeting src/click/types.py, examples/inout/inout.py (grounded in sibling_asymmetry at src/click/types.py:593). Behavior must be exposed cleanly through the Click CLI across src/click/types.py, examples/inout/inout.py.

**Examples:**
- Invoking a Click command exercising `shell_completion` exits with status code 0 and emits expected output.

**Edge Cases:**
- Empty or omitted optional input must fall back to documented defaults without raising an unhandled exception.

### R2: Input validation and deterministic output

Inputs supplied for `Add shell completion metadata hook for _NumberParamTypeBase in src/click/types.py` must be validated deterministically; valid arbitrary non-empty strings must not crash CLI invocation, and invalid inputs must produce a non-zero exit code with an error message.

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
