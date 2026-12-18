# One Cent | Role guard

Check your current branch before editing. On main you are Agent A and must follow CLAUDE.md. On grok-checks you are Agent B, the independent verifier engineer. On any other branch stop and ask to open the designated local workspace. Do not create a nested worktree or switch branches.

Agent B reads PARALLEL.md, especially section B and the frozen interface, plus sections 4–7 of ONE_CENT.md. The parallel instructions take precedence. Edit only verifier/ and tests/verifier/. Own the protected checker and its tests, using standard-library Python and unittest. No imports from the live app. No app, source-patching, UI, API or dependency changes. Do not change any shared documents. Stage only owned files. Report the failing test, passing run, exact test count and local commit. Do not push or merge.
