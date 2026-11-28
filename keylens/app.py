"""Application bootstrap shared by ``python main.py`` and ``python -m keylens``."""
from __future__ import annotations

import logging
import logging.handlers
import sys

# DPI awareness must be configured before Qt is imported.
from .win32 import enable_dpi_awareness

enable_dpi_awareness()

from PySide6.QtWidgets import QApplication  # noqa: E402

from . import APP_NAME, APP_NAME_CN, ORG_NAME, __version__  # noqa: E402
from .config import logs_dir  # noqa: E402
from .ui.main_window import MainWindow  # noqa: E402
from .ui.theme import apply_theme  # noqa: E402
from .ui.utils import app_icon  # noqa: E402


def _configure_logging() -> None:
    log_file = logs_dir() / "keylens.log"
    handler = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    stream = logging.StreamHandler()
    stream.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root.addHandler(stream)
    logging.getLogger("PIL").setLevel(logging.WARNING)


def _exception_hook(exc_type, exc, tb) -> None:  # noqa: ANN001
    logging.getLogger("KeyLens").exception("Unhandled exception", exc_info=(exc_type, exc, tb))
    sys.__excepthook__(exc_type, exc, tb)


def main() -> int:
    _configure_logging()
    sys.excepthook = _exception_hook
    logging.getLogger("KeyLens").info("Starting KeyLens %s", __version__)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(f"{APP_NAME} {APP_NAME_CN}")
    app.setOrganizationName(ORG_NAME)
    app.setWindowIcon(app_icon())
    app.setQuitOnLastWindowClosed(True)
    apply_theme(app)
    window = MainWindow()
    window.show()
    return app.exec()
