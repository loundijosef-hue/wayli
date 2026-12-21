"""Keeps the job alive inside one GitHub Actions run.  Run:  python -m mc.loop 330

GitHub's */10 cron is unreliable (runs often come hours apart), so each run loops for
`minutes`, calling mc.job.run() every ~30 s and committing state/ when it changes.
The workflow then starts the next run itself; the cron stays as a backup.
"""
import subprocess
import sys
import time
import traceback

from . import job

INTERVAL_S = 30


def git(*args) -> int:
    return subprocess.run(["git", *args]).returncode


def save_state():
    git("add", "state/")
    if git("diff", "--cached", "--quiet") != 0:
        git("commit", "-q", "-m", "state")
        if git("pull", "--rebase", "-q") != 0:
            git("rebase", "--abort")
            git("reset", "-q", "--hard", "origin/main")   # keep remote; this run's next save re-adds
            return
        git("push", "-q")


def main(minutes: float):
    end = time.time() + minutes * 60
    while True:
        t0 = time.time()
        try:
            job.run()
        except Exception:
            traceback.print_exc()
        try:
            save_state()
        except Exception:
            traceback.print_exc()
        if time.time() + INTERVAL_S >= end:
            break
        time.sleep(max(1.0, INTERVAL_S - (time.time() - t0)))


if __name__ == "__main__":
    main(float(sys.argv[1]) if len(sys.argv) > 1 else 0)
