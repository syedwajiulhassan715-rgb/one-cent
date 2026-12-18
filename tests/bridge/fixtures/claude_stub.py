"""Stand-in for the `claude` CLI in tests. Never calls a model.

Behaviour comes from environment variables:
    STUB_FIXTURE      path of a stream-json file to print line by line
    STUB_ARGS_OUT     write the received argv (JSON list) and cwd here
    STUB_STDERR       text to print on stderr
    STUB_EXIT         exit code (default 0)
    STUB_SLEEP        seconds to sleep after printing (to trigger the driver timeout)
    STUB_CHILD_PID_OUT  start a sleeping child process and write its pid here (process-tree kill check)
"""
import json
import os
import subprocess
import sys
import time

args = sys.argv[1:]
if args == ["--version"]:
    print("9.9.9 (Claude Code stub)")
    sys.exit(0)

if os.environ.get("STUB_ARGS_OUT"):
    with open(os.environ["STUB_ARGS_OUT"], "w", encoding="utf-8") as f:
        json.dump({"argv": args, "cwd": os.getcwd()}, f)

if os.environ.get("STUB_CHILD_PID_OUT"):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    with open(os.environ["STUB_CHILD_PID_OUT"], "w") as f:
        f.write(str(child.pid))

if os.environ.get("STUB_FIXTURE"):
    with open(os.environ["STUB_FIXTURE"], encoding="utf-8") as f:
        for line in f:
            sys.stdout.write(line if line.endswith("\n") else line + "\n")
            sys.stdout.flush()

if os.environ.get("STUB_STDERR"):
    sys.stderr.write(os.environ["STUB_STDERR"] + "\n")
    sys.stderr.flush()

if os.environ.get("STUB_SLEEP"):
    time.sleep(float(os.environ["STUB_SLEEP"]))

sys.exit(int(os.environ.get("STUB_EXIT", "0")))
