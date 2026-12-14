import sys
import traceback


def _log_crash():
    # The windowed exe has no console: record the error instead of losing it.
    try:
        from app.tuya_client import data_dir
        path = data_dir() / "crash.log"
    except Exception:
        import os, pathlib
        path = pathlib.Path(os.environ.get("TEMP", ".")) / "MijDim-crash.log"
    with open(path, "a", encoding="utf-8") as f:
        f.write(traceback.format_exc() + "\n")


if __name__ == "__main__":
    try:
        from app.main import main
        main()
    except SystemExit:
        raise
    except BaseException:
        _log_crash()
        if "--selftest" in sys.argv:
            out = sys.argv[sys.argv.index("--selftest") + 1]
            with open(out, "w", encoding="utf-8") as f:
                f.write(traceback.format_exc())
        sys.exit(1)
