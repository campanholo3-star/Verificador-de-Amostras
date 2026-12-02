"""Monitoramento em tempo real da pasta usando watchdog + fallback por polling."""

from __future__ import annotations

from pathlib import Path
import threading
from typing import Callable

try:
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer

    HAS_WATCHDOG = True
except ImportError:  # pragma: no cover
    FileSystemEventHandler = object  # type: ignore[misc, assignment]
    Observer = None  # type: ignore[assignment]
    HAS_WATCHDOG = False


def _folder_signature(folder: Path) -> tuple[tuple[str, int, int], ...]:
    """Gera assinatura leve do conteúdo atual da pasta para detectar alterações."""
    if not folder.exists() or not folder.is_dir():
        return ()
    items: list[tuple[str, int, int]] = []
    try:
        for entry in folder.iterdir():
            if not entry.is_file():
                continue
            try:
                st = entry.stat()
                items.append((entry.name, st.st_mtime_ns, st.st_size))
            except OSError:
                continue
    except OSError:
        return ()
    items.sort()
    return tuple(items)


class _WatchdogHandler(FileSystemEventHandler):
    def __init__(self, on_event: Callable[[], None]) -> None:
        super().__init__()
        self._on_event = on_event

    def on_any_event(self, event) -> None:  # type: ignore[override]
        if not getattr(event, "is_directory", False):
            self._on_event()


class FolderWatcher:
    """Observa uma pasta e aciona callback com debounce quando arquivos mudam."""

    def __init__(
        self,
        folder: Path | str,
        on_change: Callable[[], None],
        poll_interval: float = 1.0,
    ) -> None:
        self._folder = Path(folder)
        self._on_change = on_change
        self._poll_interval = poll_interval
        self._stop_event = threading.Event()
        self._observer = None
        self._poll_thread: threading.Thread | None = None
        self._debounce_lock = threading.Lock()
        self._debounce_timer: threading.Timer | None = None
        self._last_sig: tuple[tuple[str, int, int], ...] | None = None

    def start(self) -> None:
        self.stop()
        self._stop_event.clear()
        self._last_sig = _folder_signature(self._folder)

        if HAS_WATCHDOG and Observer is not None and self._folder.exists():
            try:
                obs = Observer()
                obs.schedule(_WatchdogHandler(self._trigger_debounced), str(self._folder), recursive=False)
                obs.start()
                self._observer = obs
            except Exception:
                self._observer = None

        self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._poll_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._debounce_lock:
            if self._debounce_timer is not None:
                self._debounce_timer.cancel()
                self._debounce_timer = None
        if self._observer is not None:
            try:
                self._observer.stop()
                self._observer.join(timeout=1.5)
            except Exception:
                pass
            self._observer = None
        if self._poll_thread is not None and self._poll_thread.is_alive():
            self._poll_thread.join(timeout=1.0)
        self._poll_thread = None

    def _trigger_debounced(self) -> None:
        if self._stop_event.is_set():
            return
        with self._debounce_lock:
            if self._debounce_timer is not None:
                self._debounce_timer.cancel()
            timer = threading.Timer(0.18, self._emit_change)
            timer.daemon = True
            self._debounce_timer = timer
            timer.start()

    def _emit_change(self) -> None:
        if not self._stop_event.is_set():
            self._on_change()

    def _poll_loop(self) -> None:
        while not self._stop_event.wait(self._poll_interval):
            sig = _folder_signature(self._folder)
            if sig != self._last_sig:
                self._last_sig = sig
                self._emit_change()
