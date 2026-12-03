"""Application start-up: HiDPI, theme, logging to a file, friendly handling of unexpected errors, CLI args."""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import sys
import tempfile
import threading
import traceback
from collections.abc import Sequence
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import QCoreApplication, QSettings, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from . import APP_ID, APP_NAME, __version__, theme

log = logging.getLogger("asciigui")


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="ascii_gui.py", description=f"{APP_NAME}: drag & drop GUI for ascii_video.py")
    p.add_argument("files", nargs="*", help="files or folders to add to the queue")
    p.add_argument("--selftest", action="store_true", help="open the window off-screen, convert a clip and exit")
    p.add_argument("--config-dir", help=argparse.SUPPRESS)  # tests / portable use
    return p.parse_args(argv)


def config_dir(override: str | None = None) -> str:
    path = override or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)
    if not path:
        path = os.path.join(os.path.expanduser("~"), ".ascii-video-studio")
    os.makedirs(path, exist_ok=True)
    return path


def setup_logging(folder: str) -> None:
    root = logging.getLogger("asciigui")
    root.setLevel(logging.INFO)
    try:
        fh = RotatingFileHandler(os.path.join(folder, "ascii_gui.log"), maxBytes=1_000_000, backupCount=2,
                                 encoding="utf-8")  # fmt: skip
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(threadName)s: %(message)s"))
        root.addHandler(fh)
    except OSError:
        pass  # read-only config folder: run without a log file


def install_excepthook(folder: str) -> None:
    """Unexpected errors are written to the log file with their traceback; the user sees one sentence."""
    showing = threading.Lock()

    def hook(kind, value, tb) -> None:
        if issubclass(kind, KeyboardInterrupt):
            QApplication.quit()
            return
        log.critical("unhandled error\n%s", "".join(traceback.format_exception(kind, value, tb)))
        app = QApplication.instance()
        if app is None or not showing.acquire(blocking=False):
            return
        try:
            QMessageBox.critical(
                app.activeWindow(),
                "Unexpected error",
                f"Something went wrong: {kind.__name__}: {value}\n\nThe app keeps running. Technical details were "
                f"saved to:\n{os.path.join(folder, 'ascii_gui.log')}",
            )
        finally:
            showing.release()

    sys.excepthook = hook
    threading.excepthook = lambda a: log.critical(
        "unhandled error in a worker\n%s", "".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback))
    )


def windows_app_id() -> None:
    if sys.platform == "win32":  # own taskbar icon/group instead of python.exe's
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"ascii.{APP_ID}")
        except (AttributeError, OSError):
            pass


def make_app(argv: list[str]) -> QApplication:
    app = QApplication.instance()
    if app is None:
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        QCoreApplication.setOrganizationName("ascii")
        QCoreApplication.setApplicationName(APP_ID)
        QCoreApplication.setApplicationVersion(__version__)
        app = QApplication(argv)
        app.setApplicationDisplayName(APP_NAME)
        theme.apply(app)
        app.setWindowIcon(theme.app_icon())
    return app


def selftest(window) -> int:
    """Off-screen end-to-end check used by install.bat and CI: preview a generated clip and export it."""
    import ascii_video as av

    from .models import Status

    result = {"code": 1}
    with tempfile.TemporaryDirectory() as tmp:
        clip = av.synthetic_gif(os.path.join(tmp, "clip.gif"))
        window._set_dest(tmp)
        for k, b in window.format_btns.items():
            b.setChecked(k == "gif")
        window.add_paths([clip])
        app = QApplication.instance()
        deadline = QTimer()
        deadline.setSingleShot(True)
        deadline.start(60_000)
        stage = {"exported": False}

        def poll() -> None:
            item = window.model.items[0] if window.model.items else None
            if item is None or deadline.remainingTime() == 0:
                app.quit()
                return
            if item.status == Status.READY and window.frames and window.preview_done and not stage["exported"]:
                stage["exported"] = True
                window.export_items([item])
            elif item.status == Status.DONE:
                ok = all(os.path.getsize(p) > 0 for p in item.outputs) and len(item.outputs) == 1
                result["code"] = 0 if ok else 1
                app.quit()
            elif item.status in (Status.FAILED, Status.INVALID, Status.CANCELLED):
                print(f"selftest: {item.status.value}: {item.message}", file=sys.stderr)
                app.quit()

        timer = QTimer()
        timer.timeout.connect(poll)
        timer.start(50)
        app.exec()
        timer.stop()
        window.close()
    print(f"ascii_gui.py: self-test {'OK' if result['code'] == 0 else 'FAILED'}", flush=True)
    return result["code"]


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.selftest:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    windows_app_id()
    app = make_app([sys.argv[0]])
    from .main_window import MainWindow  # after QApplication: widgets need it

    if args.selftest:
        folder = tempfile.mkdtemp(prefix="ascii-gui-selftest-")
        try:
            qs = QSettings(os.path.join(folder, "gui.ini"), QSettings.Format.IniFormat)
            window = MainWindow(folder, settings=qs)
            return selftest(window)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    folder = config_dir(args.config_dir)
    setup_logging(folder)
    install_excepthook(folder)
    log.info("%s %s starting (Python %s)", APP_NAME, __version__, sys.version.split()[0])
    window = MainWindow(folder)
    window.show()
    if args.files:
        QTimer.singleShot(0, lambda: window.add_paths([os.path.abspath(f) for f in args.files]))
    return app.exec()
