import faulthandler
import os
import time

# The trace reports how long the imports below took (2026-11-04)
os.environ.setdefault("NKCOLOR_ENTRY_EPOCH", repr(time.time()))

from nkcolor_webui.launcher import main  # noqa: E402


if __name__ == "__main__":
    faulthandler.enable(all_threads=True)
    raise SystemExit(main())
