# Add scoped context teardown registry for Argument in src/click/core.py

**Category:** `context_lifecycle`
**Target Modules:** `src/click/core.py`, `examples/validation/validation.py`

## Overview

Manage deterministic resource cleanup on context exit targeting src/click/core.py, examples/validation/validation.py (grounded in sibling_asymmetry at src/click/core.py:3698).

## Requirements

### R1: Core CLI behavior

Add scoped context teardown registry for Argument in src/click/core.py: Manage deterministic resource cleanup on context exit targeting src/click/core.py, examples/validation/validation.py (grounded in sibling_asymmetry at src/click/core.py:3698). Behavior must be exposed cleanly through the Click CLI across src/click/core.py, examples/validation/validation.py.

**Examples:**
- Invoking a Click command exercising `context_lifecycle` exits with status code 0 and emits expected output.

**Edge Cases:**
- Empty or omitted optional input must fall back to documented defaults without raising an unhandled exception.

### R2: Input validation and deterministic output

Inputs supplied for `Add scoped context teardown registry for Argument in src/click/core.py` must be validated deterministically; valid arbitrary non-empty strings must not crash CLI invocation, and invalid inputs must produce a non-zero exit code with an error message.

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
