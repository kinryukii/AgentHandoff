"""Frozen Windows entry point. Keep the command-line smoke test observable."""

from agenthandoff.app import main

if __name__ == "__main__":
    raise SystemExit(main())
