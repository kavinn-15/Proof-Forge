# Add structured help section layout for UsageError in src/click/exceptions.py

**Category:** `formatting_help`
**Target Modules:** `src/click/exceptions.py`, `examples/aliases/aliases.py`

## Overview

Render grouped help panels and custom epilog wrapping targeting src/click/exceptions.py, examples/aliases/aliases.py (grounded in sibling_asymmetry at src/click/exceptions.py:68).

## Requirements

### R1: Core CLI behavior

Add structured help section layout for UsageError in src/click/exceptions.py: Render grouped help panels and custom epilog wrapping targeting src/click/exceptions.py, examples/aliases/aliases.py (grounded in sibling_asymmetry at src/click/exceptions.py:68). Behavior must be exposed cleanly through the Click CLI across src/click/exceptions.py, examples/aliases/aliases.py.

**Examples:**
- Invoking a Click command exercising `formatting_help` exits with status code 0 and emits expected output.

**Edge Cases:**
- Empty or omitted optional input must fall back to documented defaults without raising an unhandled exception.

### R2: Input validation and deterministic output

Inputs supplied for `Add structured help section layout for UsageError in src/click/exceptions.py` must be validated deterministically; valid arbitrary non-empty strings must not crash CLI invocation, and invalid inputs must produce a non-zero exit code with an error message.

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
