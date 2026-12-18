"""One Cent agent bridge.

A small local process each teammate runs on their own laptop. It registers their coding agent (Claude Code,
Grok Build, or the offline fake agent) with the shared hub, receives tasks, runs the real CLI headless in a git
worktree, streams progress, turns the agent's structured question into a question card and resumes the agent
with the team's answer. See docs/HUB_CONTRACT.md (Bridge API and Bridge client sections).
"""

__all__ = ["__version__"]
__version__ = "0.1.0"
