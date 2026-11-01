import faulthandler

from nkcolor_webui.launcher import main


if __name__ == "__main__":
    faulthandler.enable(all_threads=True)
    raise SystemExit(main())
