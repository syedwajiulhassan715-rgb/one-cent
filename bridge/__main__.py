"""Entry point: python -m bridge --server http://host:8000 --token T --as jonas --agent claude-code --repo PATH"""
import sys

from bridge.runner import main

if __name__ == "__main__":
    sys.exit(main())
