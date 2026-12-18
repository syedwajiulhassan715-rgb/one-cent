"""Git worktrees for bridge tasks.

Each run of a task gets its own worktree: `<repo>/.bridge-work/<task_id>` on branch `agent/<task_id>` when that
folder and branch are free, otherwise `<repo>/.bridge-work/<task_id>-<run id>` on `agent/<task_id>-<run id>`. A run
never removes or resets another run's folder or branch, so a cancelled run that is still cleaning up cannot pull
the files out from under a new run of the same task.
The main repo's working tree is never modified: only git metadata changes (the worktree registration, the
branch, and `.bridge-work/` in `.git/info/exclude` so the folder never shows up as untracked).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from dataclasses import dataclass, field

WORK_DIR = ".bridge-work"
DIFF_CAP = 60 * 1024  # bytes
TRUNCATION_NOTE = "\n... diff truncated at 60 KB ...\n"
_FALLBACK_NAME = "One Cent bridge"
_FALLBACK_EMAIL = "bridge@one-cent.invalid"


class WorktreeError(Exception):
    pass


@dataclass
class Worktree:
    repo: str          # repo top level
    path: str          # worktree folder
    branch: str        # agent/<task_id> or agent/<task_id>-<run id>
    base: str          # commit the branch started from
    task_id: str
    run_id: str = ""


@dataclass
class WorkResult:
    commit: str | None
    diff: str
    files: list[str] = field(default_factory=list)
    truncated: bool = False


def _git(args: list[str], cwd: str, check: bool = True) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, timeout=120)
    except FileNotFoundError:
        raise WorktreeError("git is not installed or not on PATH") from None
    except subprocess.TimeoutExpired:
        raise WorktreeError(f"git {' '.join(args)} timed out") from None
    if check and proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace").strip() or proc.stdout.decode("utf-8", "replace").strip()
        raise WorktreeError(f"git {' '.join(args)} failed: {err}")
    return proc


def _out(args: list[str], cwd: str) -> str:
    return _git(args, cwd).stdout.decode("utf-8", "replace").strip()


def safe_task_id(task_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", str(task_id)).strip("._")
    if not cleaned:
        raise WorktreeError(f"unusable task id {task_id!r}")
    return cleaned


def repo_root(repo: str) -> str:
    """Top level of the git repo at `repo`; refuses anything that is not a git repo with a commit."""
    if not repo or not os.path.isdir(repo):
        raise WorktreeError(f"--repo {repo!r} is not a folder")
    proc = _git(["rev-parse", "--show-toplevel"], repo, check=False)
    if proc.returncode != 0:
        raise WorktreeError(f"{repo} is not a git repository; the bridge only runs agents inside a git repo")
    top = os.path.normpath(proc.stdout.decode("utf-8", "replace").strip())
    if _git(["rev-parse", "--verify", "-q", "HEAD"], top, check=False).returncode != 0:
        raise WorktreeError(f"{top} has no commits yet; make one commit first")
    return top


def ensure_excluded(root: str) -> None:
    """Add `.bridge-work/` to the repo's .git/info/exclude (never to .gitignore)."""
    common = _out(["rev-parse", "--git-common-dir"], root)
    if not os.path.isabs(common):
        common = os.path.join(root, common)
    info = os.path.join(common, "info")
    os.makedirs(info, exist_ok=True)
    exclude = os.path.join(info, "exclude")
    line = f"/{WORK_DIR}/"
    existing = ""
    if os.path.exists(exclude):
        with open(exclude, "r", encoding="utf-8", errors="replace") as fh:
            existing = fh.read()
    if any(l.strip() in (line, f"{WORK_DIR}/", WORK_DIR, f"/{WORK_DIR}") for l in existing.splitlines()):
        return
    with open(exclude, "a", encoding="utf-8") as fh:
        if existing and not existing.endswith("\n"):
            fh.write("\n")
        fh.write(f"# One Cent bridge worktrees\n{line}\n")


def _checked_out_branches(root: str) -> set[str]:
    out = _git(["worktree", "list", "--porcelain"], root, check=False).stdout.decode("utf-8", "replace")
    return {l[len("branch refs/heads/"):].strip() for l in out.splitlines() if l.startswith("branch refs/heads/")}


def new_run_id() -> str:
    return uuid.uuid4().hex[:8]


def create(repo: str, task_id: str, run_id: str | None = None) -> Worktree:
    """Make a fresh worktree for one run of `task_id`. Never touches a folder or branch another run is using."""
    root = repo_root(repo)
    ensure_excluded(root)
    tid = safe_task_id(task_id)
    run_id = safe_task_id(run_id) if run_id else new_run_id()
    base = _out(["rev-parse", "HEAD"], root)
    _git(["worktree", "prune"], root, check=False)   # forget registrations whose folder is gone
    busy = _checked_out_branches(root)
    name = tid
    if os.path.exists(os.path.join(root, WORK_DIR, name)) or f"agent/{name}" in busy:
        name = f"{tid}-{run_id}"
        while os.path.exists(os.path.join(root, WORK_DIR, name)) or f"agent/{name}" in busy:
            run_id = new_run_id()
            name = f"{tid}-{run_id}"
    path = os.path.join(root, WORK_DIR, name)
    branch = f"agent/{name}"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # -B resets the branch if an earlier, finished run of the same name left it behind (it is not checked out).
    _git(["worktree", "add", "-B", branch, path, base], root)
    return Worktree(repo=root, path=path, branch=branch, base=base, task_id=tid, run_id=run_id)


def _identity_args(cwd: str) -> list[str]:
    args = []
    if _git(["config", "user.name"], cwd, check=False).returncode != 0:
        args += ["-c", f"user.name={_FALLBACK_NAME}"]
    if _git(["config", "user.email"], cwd, check=False).returncode != 0:
        args += ["-c", f"user.email={_FALLBACK_EMAIL}"]
    return args


def finish(wt: Worktree, message: str, cap: int = DIFF_CAP) -> WorkResult:
    """Commit everything in the worktree and return the diff base..HEAD (capped) and changed files."""
    _git(["add", "-A"], wt.path)
    staged = _git(["diff", "--cached", "--quiet"], wt.path, check=False).returncode != 0
    if staged:
        _git([*_identity_args(wt.path), "commit", "-q", "--no-verify", "-m", message], wt.path)
    head = _out(["rev-parse", "HEAD"], wt.path)
    files_out = _out(["diff", "--name-only", f"{wt.base}..HEAD"], wt.path)
    files = [f for f in files_out.splitlines() if f.strip()]
    raw = _git(["diff", "--no-color", f"{wt.base}..HEAD"], wt.path).stdout
    diff, truncated = cap_diff(raw, cap)
    return WorkResult(commit=head if head != wt.base else None, diff=diff, files=files, truncated=truncated)


def cap_diff(raw: bytes | str, cap: int = DIFF_CAP) -> tuple[str, bool]:
    data = raw.encode("utf-8") if isinstance(raw, str) else raw
    if len(data) <= cap:
        return data.decode("utf-8", "replace"), False
    note = TRUNCATION_NOTE.encode("utf-8")
    cut = data[: max(0, cap - len(note))]
    # do not end in the middle of a line
    nl = cut.rfind(b"\n")
    if nl > 0:
        cut = cut[: nl + 1]
    return cut.decode("utf-8", "ignore") + TRUNCATION_NOTE, True


def _remove_path(root: str, path: str) -> None:
    proc = _git(["worktree", "remove", "--force", path], root, check=False)
    if proc.returncode != 0 and os.path.exists(path):
        shutil.rmtree(path, ignore_errors=True)
    _git(["worktree", "prune"], root, check=False)


def cleanup(wt: Worktree, delete_branch: bool = False) -> None:
    """Remove this run's worktree folder (and nothing else). The branch stays unless delete_branch."""
    work = os.path.normcase(os.path.abspath(os.path.join(wt.repo, WORK_DIR)))
    if os.path.normcase(os.path.dirname(os.path.abspath(wt.path))) != work:
        raise WorktreeError(f"refusing to remove {wt.path}: not a bridge worktree")
    _remove_path(wt.repo, wt.path)
    if delete_branch:
        _git(["branch", "-D", wt.branch], wt.repo, check=False)
