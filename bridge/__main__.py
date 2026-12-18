"""Entry point: python -m bridge --server http://host:8000 --token T --as jonas --agent claude-code --repo PATH

--agent is one of the registry kinds (claude-code, grok-build, codex, fake); the default agent id is
<claude|grok|codex|fake>-<person>, e.g. --agent codex --as jonas registers codex-jonas.
"""
import sys

from bridge.runner import main

if __name__ == "__main__":
    sys.exit(main())
