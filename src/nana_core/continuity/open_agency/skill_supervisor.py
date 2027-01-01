"""Reap only this invocation's bubblewrap helpers, including orphaned namespace init."""

import ctypes
import os
import signal
import subprocess
import sys


def main():
    # A process-wide subreaper in Core would also adopt unrelated services.
    # This host-only shim runs with -I -S and never imports or reads the skill.
    prctl = ctypes.CDLL(None).prctl
    set_pdeathsig, set_child_subreaper = 1, 36
    if (prctl(set_pdeathsig, signal.SIGKILL, 0, 0, 0)
            or os.getppid() != int(sys.argv[1])
            or prctl(set_child_subreaper, 1, 0, 0, 0)):
        return 1
    try:
        # Reserve time for cleanup within Core's three-second hard limit.
        result = subprocess.run(sys.argv[2:], timeout=2.75, check=False)
        return int(result.returncode != 0)
    except subprocess.TimeoutExpired:
        return 124
    finally:
        try:
            while True:
                os.wait()
        except ChildProcessError:
            pass


if __name__ == "__main__":
    sys.exit(main())
