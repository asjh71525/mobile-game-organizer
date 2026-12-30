"""啟動器：更新後重新啟動；新版起不來就還原舊版。"""
import subprocess
import sys
import time

from .update import restore      # 先載入，新版壞掉時才還原得回來

RESTART = 3


def main(run=subprocess.call, args=None):
    extra = list(sys.argv[1:] if args is None else args)
    updated = False
    while True:
        start = time.time()
        code = run([sys.executable, "-m", "organizer.server", *extra])
        if code == RESTART:
            updated = True
        elif code and updated and time.time() - start < 20:
            if not restore():
                return code
            print("新版無法啟動，已還原舊版", flush=True)
            updated = False
        else:
            return code
        extra = [*extra, "--no-browser"] if "--no-browser" not in extra else extra


if __name__ == "__main__":
    sys.exit(main())
