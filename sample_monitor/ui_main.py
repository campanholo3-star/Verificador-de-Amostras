"""Interface principal do Verificador de Amostras Espectrais."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import io
import math
import os
from pathlib import Path
import struct
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Callable
import wave

from .analyzer import AnalysisConfig, AnalysisResult, SUPPORTED_EXTENSIONS, analyze_folder
from .config import (
    AppSettings,
    DEFAULT_CONFIG_PATH,
    compute_blank_progress,
    get_resource_path,
    load_settings,
    blank_limit_reached,
    resolve_blank_baseline,
    save_settings,
)
from .sequence import ExtractionMode, parse_sequence_spec
from .ui_floating import FloatingMonitorWidget
from .watcher import FolderWatcher

try:
    from PIL import Image, ImageTk

    HAS_PIL_TK = True
except ImportError:  # pragma: no cover
    Image = None  # type: ignore[assignment]
    ImageTk = None  # type: ignore[assignment]
    HAS_PIL_TK = False

try:
    import winsound

    HAS_WINSOUND = True
except ImportError:  # pragma: no cover
    winsound = None  # type: ignore[assignment]
    HAS_WINSOUND = False


def _set_windows_app_id() -> None:
    """Define AppUserModelID próprio para a barra de tarefas usar o ícone do app."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "VerificadorAmostras.Espectral.1"
            )
        except Exception:
            pass


def _build_bell_wav_bytes() -> bytes:
    """Sintetiza em memória um som sutil e perceptivo de sininho duplo (WAV PCM 16-bit)."""
    sample_rate = 22050
    duration = 0.40
    total_samples = int(sample_rate * duration)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(total_samples):
            t = i / sample_rate
            sig = 0.0
            # Nota 1: sininho suave (E6 + harmônico leve)
            if t < 0.24:
                env1 = min(1.0, t / 0.008) * math.exp(-t * 14.0)
                sig += env1 * (0.75 * math.sin(2.0 * math.pi * 1318.51 * t) + 0.25 * math.sin(2.0 * math.pi * 2637.02 * t))
            # Nota 2: toque de resposta mais agudo e cristalino (A6)
            if t >= 0.11:
                t2 = t - 0.11
                env2 = min(1.0, t2 / 0.008) * math.exp(-t2 * 11.5)
                sig += env2 * (0.80 * math.sin(2.0 * math.pi * 1760.00 * t2) + 0.20 * math.sin(2.0 * math.pi * 3520.00 * t2))
            sample_val = max(-32767, min(32767, int(sig * 7200)))
            frames.extend(struct.pack("<h", sample_val))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


_BELL_WAV_BYTES: bytes = _build_bell_wav_bytes()


def _play_alert_sound() -> None:
    if HAS_WINSOUND and winsound is not None:
        try:
            winsound.PlaySound(_BELL_WAV_BYTES, winsound.SND_MEMORY | winsound.SND_ASYNC)
            return
        except RuntimeError:
            pass


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", wintypes.UINT),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", wintypes.LPVOID),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def _move_to_recycle_bin(path: Path) -> bool:
    """Move arquivo para a Lixeira no Windows (ou remove se não disponível)."""
    if not path.exists():
        return True
    if sys.platform == "win32":
        try:
            op = _SHFILEOPSTRUCTW()
            op.hwnd = None
            op.wFunc = 3  # FO_DELETE
            op.pFrom = str(path.resolve()) + "\0\0"
            op.pTo = None
            op.fFlags = 0x0040 | 0x0010 | 0x0004 | 0x0400  # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
            op.fAnyOperationsAborted = False
            op.hNameMappings = None
            op.lpszProgressTitle = None
            rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
            if rc == 0 and not path.exists():
                return True
        except Exception:
            pass
    try:
        path.unlink(missing_ok=True)
        return not path.exists()
    except OSError:
        return False


class AnimatedToggle(tk.Canvas):
    """Botão ON/OFF animado com indicador pulsante quando ativo."""

    def __init__(
        self,
        master: tk.Misc,
        initial_state: bool = False,
        on_toggle: Callable[[bool], None] | None = None,
    ) -> None:
        super().__init__(
            master,
            width=156,
            height=44,
            bg="#0F172A",
            highlightthickness=0,
            cursor="hand2",
        )
        self._is_on = initial_state
        self._on_toggle = on_toggle
        self._anim_pos = 1.0 if initial_state else 0.0
        self._anim_after_id: str | None = None
        self._pulse_after_id: str | None = None
        self._pulse_phase = False

        self.bind("<Button-1>", self._handle_click)
        self._redraw()
        if self._is_on:
            self._start_pulse()

    @property
    def is_on(self) -> bool:
        return self._is_on

    def set_state(self, state: bool, notify: bool = False) -> None:
        if self._is_on == state:
            return
        self._is_on = state
        self._animate_to(1.0 if state else 0.0)
        if state:
            self._start_pulse()
        else:
            self._stop_pulse()
        if notify and self._on_toggle is not None:
            self._on_toggle(self._is_on)

    def _handle_click(self, _event: tk.Event) -> None:
        self.set_state(not self._is_on, notify=True)

    def _animate_to(self, target: float) -> None:
        if self._anim_after_id is not None:
            self.after_cancel(self._anim_after_id)
            self._anim_after_id = None

        step = 0.16 if target > self._anim_pos else -0.16
        next_pos = self._anim_pos + step
        done = (step > 0 and next_pos >= target) or (step < 0 and next_pos <= target)
        self._anim_pos = target if done else next_pos
        self._redraw()
        if not done:
            self._anim_after_id = self.after(16, lambda: self._animate_to(target))

    def _start_pulse(self) -> None:
        if self._pulse_after_id is not None:
            return
        self._pulse_tick()

    def _pulse_tick(self) -> None:
        if not self._is_on or not self.winfo_exists():
            self._pulse_after_id = None
            return
        self._pulse_phase = not self._pulse_phase
        self._redraw()
        self._pulse_after_id = self.after(650, self._pulse_tick)

    def _stop_pulse(self) -> None:
        if self._pulse_after_id is not None:
            try:
                self.after_cancel(self._pulse_after_id)
            except tk.TclError:
                pass
            self._pulse_after_id = None
        self._pulse_phase = False
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        w, h = 156, 44
        pad = 3
        r = (h - 2 * pad) // 2

        track_bg = "#065F46" if self._anim_pos >= 0.5 else "#1E293B"
        border_col = "#22C55E" if self._anim_pos >= 0.5 else "#475569"

        # Pílula de fundo
        self._draw_rounded_rect(2, 2, w - 2, h - 2, radius=20, fill=track_bg, outline=border_col, width=2)

        # Halo pulsante ao redor do botão deslizante quando ligado
        travel = w - 2 * pad - 2 * r - 4
        cx = pad + 2 + r + travel * self._anim_pos
        cy = h / 2

        if self._is_on and self._pulse_phase:
            self.create_oval(
                cx - r - 4,
                cy - r - 4,
                cx + r + 4,
                cy + r + 4,
                outline="#4ADE80",
                width=2,
            )

        # Texto ON / OFF no lado oposto ao círculo
        if self._anim_pos >= 0.5:
            self.create_text(
                52,
                cy,
                text="ON • ATIVO",
                fill="#ECFDF5",
                font=("Segoe UI", 9, "bold"),
            )
            thumb_fill = "#22C55E"
        else:
            self.create_text(
                100,
                cy,
                text="OFF • PARADO",
                fill="#CBD5E1",
                font=("Segoe UI", 9, "bold"),
            )
            thumb_fill = "#94A3B8"

        self.create_oval(
            cx - r + 2,
            cy - r + 2,
            cx + r - 2,
            cy + r - 2,
            fill=thumb_fill,
            outline="#FFFFFF",
            width=1.5,
        )

    def _draw_rounded_rect(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        radius: float,
        **kwargs,
    ) -> None:
        points = [
            x1 + radius, y1,
            x2 - radius, y1,
            x2, y1,
            x2, y1 + radius,
            x2, y2 - radius,
            x2, y2,
            x2 - radius, y2,
            x1 + radius, y2,
            x1, y2,
            x1, y2 - radius,
            x1, y1 + radius,
            x1, y1,
        ]
        self.create_polygon(points, smooth=True, **kwargs)


class ConfirmResetDialog(tk.Toplevel):
    """Diálogo explícito Sim / Não para confirmação de reset."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master)
        self.confirmed = False
        self.title("Confirmar Reset")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self.configure(bg="#0F172A")

        frame = tk.Frame(self, bg="#0F172A", padx=20, pady=18)
        frame.pack(fill="both", expand=True)

        tk.Label(
            frame,
            text="Deseja resetar a contagem?",
            font=("Segoe UI", 12, "bold"),
            fg="#F8FAFC",
            bg="#0F172A",
            anchor="w",
        ).pack(fill="x")

        tk.Label(
            frame,
            text=(
                "Isso irá limpar os alertas atuais e reiniciar a sequência\n"
                "a partir do início do lote configurado."
            ),
            font=("Segoe UI", 9),
            fg="#CBD5E1",
            bg="#0F172A",
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(8, 16))

        btn_row = tk.Frame(frame, bg="#0F172A")
        btn_row.pack(fill="x")

        tk.Button(
            btn_row,
            text="Não",
            font=("Segoe UI", 10, "bold"),
            fg="#E2E8F0",
            bg="#334155",
            activebackground="#475569",
            activeforeground="#FFFFFF",
            bd=0,
            padx=20,
            pady=7,
            cursor="hand2",
            command=self._choose_no,
        ).pack(side="right", padx=(8, 0))

        tk.Button(
            btn_row,
            text="Sim",
            font=("Segoe UI", 10, "bold"),
            fg="#FFFFFF",
            bg="#EF4444",
            activebackground="#DC2626",
            activeforeground="#FFFFFF",
            bd=0,
            padx=22,
            pady=7,
            cursor="hand2",
            command=self._choose_yes,
        ).pack(side="right")

        self.bind("<Escape>", lambda _e: self._choose_no())
        self.protocol("WM_DELETE_WINDOW", self._choose_no)

        self.update_idletasks()
        px = master.winfo_rootx() + (master.winfo_width() - self.winfo_width()) // 2
        py = master.winfo_rooty() + (master.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(20, px)}+{max(20, py)}")
        self.wait_window(self)

    def _choose_yes(self) -> None:
        self.confirmed = True
        self.destroy()

    def _choose_no(self) -> None:
        self.confirmed = False
        self.destroy()


class ConfirmRepeatDialog(tk.Toplevel):
    """Diálogo Sim / Não para excluir os arquivos de amostra incorreta e refazer."""

    def __init__(
        self,
        master: tk.Misc,
        sample_id: str,
        file_count: int,
        expected_label: str,
    ) -> None:
        super().__init__(master)
        self.confirmed = False
        self.title("Repetir Amostra")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self.configure(bg="#0F172A")

        frame = tk.Frame(self, bg="#0F172A", padx=20, pady=18)
        frame.pack(fill="both", expand=True)

        tk.Label(
            frame,
            text=f"Deseja excluir os arquivos da amostra {sample_id}?",
            font=("Segoe UI", 12, "bold"),
            fg="#F8FAFC",
            bg="#0F172A",
            anchor="w",
        ).pack(fill="x")

        tk.Label(
            frame,
            text=(
                f"A amostra {sample_id} ficou com {file_count} arquivo(s) (esperado: {expected_label}).\n"
                "Ao escolher Sim, esses arquivos serão enviados para a Lixeira e a contagem "
                "voltará para a amostra anterior até refazer a leitura."
            ),
            font=("Segoe UI", 9),
            fg="#CBD5E1",
            bg="#0F172A",
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(8, 16))

        btn_row = tk.Frame(frame, bg="#0F172A")
        btn_row.pack(fill="x")

        tk.Button(
            btn_row,
            text="Não",
            font=("Segoe UI", 10, "bold"),
            fg="#E2E8F0",
            bg="#334155",
            activebackground="#475569",
            activeforeground="#FFFFFF",
            bd=0,
            padx=20,
            pady=7,
            cursor="hand2",
            command=self._choose_no,
        ).pack(side="right", padx=(8, 0))

        tk.Button(
            btn_row,
            text="Sim",
            font=("Segoe UI", 10, "bold"),
            fg="#FFFFFF",
            bg="#DC2626",
            activebackground="#B91C1C",
            activeforeground="#FFFFFF",
            bd=0,
            padx=22,
            pady=7,
            cursor="hand2",
            command=self._choose_yes,
        ).pack(side="right")

        self.bind("<Escape>", lambda _e: self._choose_no())
        self.protocol("WM_DELETE_WINDOW", self._choose_no)

        self.update_idletasks()
        px = master.winfo_rootx() + (master.winfo_width() - self.winfo_width()) // 2
        py = master.winfo_rooty() + (master.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(20, px)}+{max(20, py)}")
        self.wait_window(self)

    def _choose_yes(self) -> None:
        self.confirmed = True
        self.destroy()

    def _choose_no(self) -> None:
        self.confirmed = False
        self.destroy()


class ConfirmCombineDialog(tk.Toplevel):
    """Diálogo Sim / Não para excluir os arquivos combine antes de tratar a amostra."""

    def __init__(self, master: tk.Misc, filenames: tuple[str, ...]) -> None:
        super().__init__(master)
        self.confirmed = False
        self.title("Excluir Combine")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self.configure(bg="#0F172A")

        frame = tk.Frame(self, bg="#0F172A", padx=20, pady=18)
        frame.pack(fill="both", expand=True)

        plural = len(filenames) != 1
        tk.Label(
            frame,
            text="Deseja excluir os arquivos combine?" if plural else "Deseja excluir o arquivo combine?",
            font=("Segoe UI", 12, "bold"),
            fg="#F8FAFC",
            bg="#0F172A",
            anchor="w",
        ).pack(fill="x")

        shown = filenames[:6]
        names = "\n".join(f"• {name}" for name in shown)
        if len(filenames) > len(shown):
            names += f"\n… e mais {len(filenames) - len(shown)}"
        tk.Label(
            frame,
            text=f"{names}\n\nAo escolher Sim, serão enviados para a Lixeira.",
            font=("Segoe UI", 9),
            fg="#CBD5E1",
            bg="#0F172A",
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(8, 16))

        btn_row = tk.Frame(frame, bg="#0F172A")
        btn_row.pack(fill="x")

        tk.Button(
            btn_row,
            text="Não",
            font=("Segoe UI", 10, "bold"),
            fg="#E2E8F0",
            bg="#334155",
            activebackground="#475569",
            activeforeground="#FFFFFF",
            bd=0,
            padx=20,
            pady=7,
            cursor="hand2",
            command=self._choose_no,
        ).pack(side="right", padx=(8, 0))

        tk.Button(
            btn_row,
            text="Sim",
            font=("Segoe UI", 10, "bold"),
            fg="#FFFFFF",
            bg="#D97706",
            activebackground="#B45309",
            activeforeground="#FFFFFF",
            bd=0,
            padx=22,
            pady=7,
            cursor="hand2",
            command=self._choose_yes,
        ).pack(side="right")

        self.bind("<Escape>", lambda _e: self._choose_no())
        self.protocol("WM_DELETE_WINDOW", self._choose_no)

        self.update_idletasks()
        px = master.winfo_rootx() + (master.winfo_width() - self.winfo_width()) // 2
        py = master.winfo_rooty() + (master.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(20, px)}+{max(20, py)}")
        self.wait_window(self)

    def _choose_yes(self) -> None:
        self.confirmed = True
        self.destroy()

    def _choose_no(self) -> None:
        self.confirmed = False
        self.destroy()


class ConfirmBlankDialog(tk.Toplevel):
    """Diálogo Sim / Não para confirmar a leitura do Branco e reiniciar a contagem."""

    def __init__(
        self,
        master: tk.Misc,
        since_blank: int,
        interval: int,
    ) -> None:
        super().__init__(master)
        self.confirmed = False
        self.title("Confirmar Branco")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self.configure(bg="#0F172A")

        frame = tk.Frame(self, bg="#0F172A", padx=20, pady=18)
        frame.pack(fill="both", expand=True)

        header = tk.Frame(frame, bg="#0F172A")
        header.pack(fill="x")
        ball = tk.Canvas(header, width=18, height=18, bg="#0F172A", highlightthickness=0, bd=0)
        ball.pack(side="left", padx=(0, 8))
        ball.create_oval(2, 2, 16, 16, fill="#FFFFFF", outline="#CBD5E1", width=1.2)

        tk.Label(
            header,
            text="Confirmar a contagem de amostra para o próximo branco?",
            font=("Segoe UI", 11, "bold"),
            fg="#F8FAFC",
            bg="#0F172A",
            anchor="w",
        ).pack(side="left", fill="x")

        tk.Label(
            frame,
            text=(
                f"Amostras lidas desde o último branco: {since_blank} de {interval}.\n"
                f"Ao confirmar Sim, a contagem voltará para {interval} amostra(s)."
            ),
            font=("Segoe UI", 9),
            fg="#CBD5E1",
            bg="#0F172A",
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(10, 16))

        btn_row = tk.Frame(frame, bg="#0F172A")
        btn_row.pack(fill="x")

        tk.Button(
            btn_row,
            text="Não",
            font=("Segoe UI", 10, "bold"),
            fg="#E2E8F0",
            bg="#334155",
            activebackground="#475569",
            activeforeground="#FFFFFF",
            bd=0,
            padx=20,
            pady=7,
            cursor="hand2",
            command=self._choose_no,
        ).pack(side="right", padx=(8, 0))

        tk.Button(
            btn_row,
            text="Sim",
            font=("Segoe UI", 10, "bold"),
            fg="#FFFFFF",
            bg="#16A34A",
            activebackground="#15803D",
            activeforeground="#FFFFFF",
            bd=0,
            padx=22,
            pady=7,
            cursor="hand2",
            command=self._choose_yes,
        ).pack(side="right")

        self.bind("<Escape>", lambda _e: self._choose_no())
        self.protocol("WM_DELETE_WINDOW", self._choose_no)

        self.update_idletasks()
        px = master.winfo_rootx() + (master.winfo_width() - self.winfo_width()) // 2
        py = master.winfo_rooty() + (master.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(20, px)}+{max(20, py)}")
        self.wait_window(self)

    def _choose_yes(self) -> None:
        self.confirmed = True
        self.destroy()

    def _choose_no(self) -> None:
        self.confirmed = False
        self.destroy()


class SampleVerifierApp(tk.Tk):
    """Janela principal do Verificador e Contador de Amostras."""

    def __init__(self, config_path: Path | None = None) -> None:
        _set_windows_app_id()
        super().__init__()
        self.title("Verificador de Amostras Espectrais")
        self.geometry("1120x780")
        self.minsize(980, 700)
        self.configure(bg="#0B1120")

        self._app_icon_photo = None
        icon_path = get_resource_path("verificador.ico")
        if icon_path.exists():
            try:
                self.iconbitmap(str(icon_path))
            except tk.TclError:
                pass
            if HAS_PIL_TK and Image is not None and ImageTk is not None:
                try:
                    img = Image.open(icon_path)
                    self._app_icon_photo = ImageTk.PhotoImage(img)
                    self.iconphoto(True, self._app_icon_photo)
                except Exception:
                    pass

        self._config_path = config_path or DEFAULT_CONFIG_PATH
        self._settings: AppSettings = load_settings(self._config_path)
        self._watcher: FolderWatcher | None = None
        self._floating: FloatingMonitorWidget | None = None
        self._ignored_baseline: frozenset[str] = frozenset()
        self._corrected_files: frozenset[str] = frozenset()
        self._floating_muted_alerts: set[tuple[str, str]] = set()
        self._just_corrected: bool = False
        self._last_alert_signature: tuple[tuple[str, str], ...] = ()
        self._last_result: AnalysisResult | None = None
        self._last_check_batch_end: bool = False
        self._dirty_event = threading.Event()
        self._poll_after_id: str | None = None
        self._last_pending_refresh_mono: float = 0.0
        self._blank_baseline_completed: int = resolve_blank_baseline(
            self._settings.blank_baseline_completed,
            self._settings.blank_baseline_folder,
            self._settings.folder_path,
        )
        self._blank_alerted: bool = False

        self._init_vars()
        self._configure_styles()
        self._build_ui()
        self._update_custom_bounds_state()
        self._update_verification_mode_state()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._poll_after_id = self.after(120, self._poll_watcher_signal)

    def _init_vars(self) -> None:
        mode_alias = {"7": "inno", "6": "texas", "spectra": "texas", "6-7": "both"}
        raw_files_mode = self._settings.files_per_sample_mode
        normalized_files_mode = mode_alias.get(raw_files_mode, raw_files_mode)
        raw_verif = self._settings.verification_mode
        verif_mode = raw_verif if raw_verif in ("sequential", "automatic") else "sequential"
        raw_ext = self._settings.extraction_mode
        ext_mode = raw_ext if raw_ext in ("auto", "first_block") else "auto"

        self.var_folder = tk.StringVar(value=self._settings.folder_path)
        self.var_verif_mode = tk.StringVar(value=verif_mode)
        self.var_start = tk.StringVar(value=self._settings.start_sample)
        self.var_end = tk.StringVar(value=self._settings.end_sample)
        self.var_prefix = tk.StringVar(value=self._settings.batch_prefix)
        self.var_step = tk.IntVar(value=self._settings.step)
        self.var_files_mode = tk.StringVar(value=normalized_files_mode)
        self.var_custom_min = tk.IntVar(value=self._settings.custom_min_files)
        self.var_custom_max = tk.IntVar(value=self._settings.custom_max_files)
        self.var_extra_kw = tk.StringVar(value=self._settings.extra_keywords or "combine")
        self.var_extraction_mode = tk.StringVar(value=ext_mode)
        self.var_filter_start = tk.BooleanVar(value=self._settings.filter_from_batch_start)
        self.var_only_new = tk.BooleanVar(value=self._settings.only_new_files_mode)
        self.var_warn_unrec = tk.BooleanVar(value=self._settings.warn_unrecognized)
        self.var_sound = tk.BooleanVar(value=self._settings.sound_alert)
        self.var_blank_interval = tk.IntVar(value=max(0, int(self._settings.blank_interval_samples)))

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(
            "Dark.Treeview",
            background="#111827",
            foreground="#E2E8F0",
            fieldbackground="#111827",
            borderwidth=0,
            rowheight=26,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Dark.Treeview.Heading",
            background="#1E293B",
            foreground="#94A3B8",
            font=("Segoe UI", 9, "bold"),
            borderwidth=0,
        )
        style.map("Dark.Treeview", background=[("selected", "#1D4ED8")])

    def _build_ui(self) -> None:
        # 1) Cabeçalho com título, Reset e Botão ON/OFF animado
        header = tk.Frame(self, bg="#0F172A", padx=18, pady=12)
        header.pack(fill="x")

        title_box = tk.Frame(header, bg="#0F172A")
        title_box.pack(side="left", fill="y")

        tk.Label(
            title_box,
            text="Verificador e Contador de Amostras",
            font=("Segoe UI", 16, "bold"),
            fg="#F8FAFC",
            bg="#0F172A",
        ).pack(anchor="w")

        tk.Label(
            title_box,
            text="Controle automático de sequência, duplicidades, sensor (6-7 arquivos) e combine",
            font=("Segoe UI", 9),
            fg="#94A3B8",
            bg="#0F172A",
        ).pack(anchor="w")

        controls_box = tk.Frame(header, bg="#0F172A")
        controls_box.pack(side="right")

        self._btn_verify_now = tk.Button(
            controls_box,
            text="Verificar Agora",
            font=("Segoe UI", 9, "bold"),
            fg="#E2E8F0",
            bg="#1E293B",
            activebackground="#334155",
            activeforeground="#FFFFFF",
            bd=0,
            padx=12,
            pady=9,
            cursor="hand2",
            command=self._verify_once_manual,
        )
        self._btn_verify_now.pack(side="left", padx=(0, 8))

        self._btn_reset = tk.Button(
            controls_box,
            text="Reset",
            font=("Segoe UI", 9, "bold"),
            fg="#FEF2F2",
            bg="#991B1B",
            activebackground="#DC2626",
            activeforeground="#FFFFFF",
            bd=0,
            padx=14,
            pady=9,
            cursor="hand2",
            command=self._handle_reset,
        )
        self._btn_reset.pack(side="left", padx=(0, 14))

        self._toggle = AnimatedToggle(
            controls_box,
            initial_state=False,
            on_toggle=self._handle_toggle,
        )
        self._toggle.pack(side="left")

        # 2) Área de configuração
        cfg_wrap = tk.Frame(self, bg="#0B1120", padx=16, pady=10)
        cfg_wrap.pack(fill="x")

        # Pasta monitorada
        folder_card = tk.Frame(cfg_wrap, bg="#111827", padx=14, pady=10, highlightbackground="#1E293B", highlightthickness=1)
        folder_card.pack(fill="x", pady=(0, 8))

        tk.Label(
            folder_card,
            text="Pasta de contagem dos arquivos (Excel / CSV):",
            font=("Segoe UI", 9, "bold"),
            fg="#CBD5E1",
            bg="#111827",
        ).pack(anchor="w")

        folder_row = tk.Frame(folder_card, bg="#111827")
        folder_row.pack(fill="x", pady=(5, 0))

        self._entry_folder = tk.Entry(
            folder_row,
            textvariable=self.var_folder,
            font=("Segoe UI", 10),
            bg="#0F172A",
            fg="#F8FAFC",
            insertbackground="#F8FAFC",
            relief="flat",
            highlightbackground="#334155",
            highlightthickness=1,
        )
        self._entry_folder.pack(side="left", fill="x", expand=True, ipady=5)

        tk.Button(
            folder_row,
            text="Procurar...",
            font=("Segoe UI", 9, "bold"),
            fg="#FFFFFF",
            bg="#2563EB",
            activebackground="#1D4ED8",
            activeforeground="#FFFFFF",
            bd=0,
            padx=14,
            pady=6,
            cursor="hand2",
            command=self._browse_folder,
        ).pack(side="left", padx=(8, 0))

        # Grade de 2 colunas com largura uniforme para evitar deformação ao digitar
        grid_frame = tk.Frame(cfg_wrap, bg="#0B1120")
        grid_frame.pack(fill="x")
        grid_frame.columnconfigure(0, weight=1, uniform="cfg_half")
        grid_frame.columnconfigure(1, weight=1, uniform="cfg_half")

        # Card Esquerdo: Faixa do Lote & Modo
        lot_card = tk.Frame(grid_frame, bg="#111827", padx=14, pady=10, highlightbackground="#1E293B", highlightthickness=1)
        lot_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        lot_card.columnconfigure(1, weight=1)
        lot_card.columnconfigure(3, weight=1)

        tk.Label(
            lot_card,
            text="Modo de Verificação e Identificação",
            font=("Segoe UI", 10, "bold"),
            fg="#F8FAFC",
            bg="#111827",
        ).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))

        tk.Label(lot_card, text="Modo:", font=("Segoe UI", 9), fg="#CBD5E1", bg="#111827").grid(
            row=1, column=0, sticky="w"
        )
        mode_box = tk.Frame(lot_card, bg="#111827")
        mode_box.grid(row=1, column=1, columnspan=3, sticky="w")
        tk.Radiobutton(
            mode_box,
            text="Sequencial (ordem e falhas)",
            variable=self.var_verif_mode,
            value="sequential",
            bg="#111827",
            fg="#E2E8F0",
            selectcolor="#0F172A",
            activebackground="#111827",
            activeforeground="#FFFFFF",
            font=("Segoe UI", 9),
            command=self._update_verification_mode_state,
        ).pack(side="left", padx=(0, 12))
        tk.Radiobutton(
            mode_box,
            text="Automático (Aleatório / sem ordem)",
            variable=self.var_verif_mode,
            value="automatic",
            bg="#111827",
            fg="#4ADE80",
            selectcolor="#0F172A",
            activebackground="#111827",
            activeforeground="#FFFFFF",
            font=("Segoe UI", 9, "bold"),
            command=self._update_verification_mode_state,
        ).pack(side="left")

        tk.Label(lot_card, text="Amostra inicial:", font=("Segoe UI", 9), fg="#CBD5E1", bg="#111827").grid(
            row=2, column=0, sticky="w", pady=(8, 0)
        )
        self._entry_start = tk.Entry(
            lot_card,
            textvariable=self.var_start,
            width=12,
            font=("Segoe UI", 10, "bold"),
            bg="#0F172A",
            fg="#4ADE80",
            disabledbackground="#1E293B",
            disabledforeground="#64748B",
            insertbackground="#F8FAFC",
            relief="flat",
            highlightbackground="#334155",
            highlightthickness=1,
        )
        self._entry_start.grid(row=2, column=1, sticky="ew", padx=(6, 10), pady=(8, 0), ipady=3)

        tk.Label(lot_card, text="Amostra final (opc.):", font=("Segoe UI", 9), fg="#CBD5E1", bg="#111827").grid(
            row=2, column=2, sticky="w", pady=(8, 0)
        )
        self._entry_end = tk.Entry(
            lot_card,
            textvariable=self.var_end,
            width=12,
            font=("Segoe UI", 10),
            bg="#0F172A",
            fg="#F8FAFC",
            disabledbackground="#1E293B",
            disabledforeground="#64748B",
            insertbackground="#F8FAFC",
            relief="flat",
            highlightbackground="#334155",
            highlightthickness=1,
        )
        self._entry_end.grid(row=2, column=3, sticky="ew", padx=(6, 0), pady=(8, 0), ipady=3)

        # Prefixo opcional e Direção
        tk.Label(lot_card, text="Prefixo / texto:", font=("Segoe UI", 9), fg="#CBD5E1", bg="#111827").grid(
            row=3, column=0, sticky="w", pady=(8, 0)
        )
        tk.Entry(
            lot_card,
            textvariable=self.var_prefix,
            width=12,
            font=("Segoe UI", 9),
            bg="#0F172A",
            fg="#F8FAFC",
            insertbackground="#F8FAFC",
            relief="flat",
            highlightbackground="#334155",
            highlightthickness=1,
        ).grid(row=3, column=1, sticky="ew", padx=(6, 10), pady=(8, 0), ipady=3)

        dir_box = tk.Frame(lot_card, bg="#111827")
        dir_box.grid(row=3, column=2, columnspan=2, sticky="w", pady=(8, 0))
        self._radio_step_up = tk.Radiobutton(
            dir_box,
            text="Crescente (+1)",
            variable=self.var_step,
            value=1,
            bg="#111827",
            fg="#E2E8F0",
            selectcolor="#0F172A",
            activebackground="#111827",
            activeforeground="#FFFFFF",
            font=("Segoe UI", 9),
        )
        self._radio_step_up.pack(side="left", padx=(0, 8))
        self._radio_step_down = tk.Radiobutton(
            dir_box,
            text="Decrescente (-1)",
            variable=self.var_step,
            value=-1,
            bg="#111827",
            fg="#E2E8F0",
            selectcolor="#0F172A",
            activebackground="#111827",
            activeforeground="#FFFFFF",
            font=("Segoe UI", 9),
        )
        self._radio_step_down.pack(side="left")

        tk.Label(lot_card, text="Leitura do nome:", font=("Segoe UI", 9), fg="#CBD5E1", bg="#111827").grid(
            row=4, column=0, sticky="w", pady=(8, 0)
        )
        ext_box = tk.Frame(lot_card, bg="#111827")
        ext_box.grid(row=4, column=1, columnspan=3, sticky="ew", pady=(8, 0))

        self._combo_ext = ttk.Combobox(
            ext_box,
            state="readonly",
            width=26,
            values=[
                "auto - Automático",
                "first_block - 1º bloco do nome",
            ],
        )
        mode_map = {
            "auto": 0,
            "first_block": 1,
        }
        self._combo_ext.current(mode_map.get(self.var_extraction_mode.get(), 0))
        self._combo_ext.bind("<<ComboboxSelected>>", self._on_ext_combo_change)
        self._combo_ext.pack(side="left")

        # Configuração do Branco padrão (ícone bola branca + título Branco + campo abaixo)
        blank_card = tk.Frame(
            lot_card,
            bg="#172554",
            highlightbackground="#93C5FD",
            highlightthickness=1,
            padx=10,
            pady=7,
        )
        blank_card.grid(row=5, column=0, columnspan=4, sticky="ew", pady=(10, 0))

        blank_left = tk.Frame(blank_card, bg="#172554")
        blank_left.pack(side="left", fill="x", expand=True)

        blank_title_row = tk.Frame(blank_left, bg="#172554")
        blank_title_row.pack(anchor="w")

        self._panel_blank_ball = tk.Canvas(
            blank_title_row,
            width=20,
            height=20,
            bg="#172554",
            highlightthickness=0,
            bd=0,
        )
        self._panel_blank_ball.pack(side="left", padx=(0, 6))
        self._panel_blank_ball.create_oval(2, 2, 18, 18, fill="#FFFFFF", outline="#CBD5E1", width=1.5)

        tk.Label(
            blank_title_row,
            text="Branco (alerta a cada X amostras)",
            font=("Segoe UI", 9, "bold"),
            fg="#FFFFFF",
            bg="#172554",
        ).pack(side="left")

        blank_input_row = tk.Frame(blank_left, bg="#172554")
        blank_input_row.pack(anchor="w", pady=(5, 0))

        self._spin_blank_interval = tk.Spinbox(
            blank_input_row,
            from_=0,
            to=500,
            width=5,
            textvariable=self.var_blank_interval,
            font=("Segoe UI", 10, "bold"),
            bg="#0F172A",
            fg="#FFFFFF",
            buttonbackground="#334155",
            relief="flat",
            highlightbackground="#93C5FD",
            highlightthickness=1,
            command=self._on_blank_interval_changed,
        )
        self._spin_blank_interval.pack(side="left")
        self._spin_blank_interval.bind("<KeyRelease>", self._on_blank_interval_changed)
        self._spin_blank_interval.bind("<FocusOut>", self._on_blank_interval_changed)

        tk.Label(
            blank_input_row,
            text="amostras até o próximo branco (0 = desativado)",
            font=("Segoe UI", 8),
            fg="#DBEAFE",
            bg="#172554",
        ).pack(side="left", padx=(6, 0))

        blank_right = tk.Frame(blank_card, bg="#172554")
        blank_right.pack(side="right", padx=(8, 0))

        self._lbl_panel_blank_status = tk.Label(
            blank_right,
            text=f"Faltam: {max(0, int(self._settings.blank_interval_samples))} (0/{max(0, int(self._settings.blank_interval_samples))})",
            font=("Segoe UI", 8, "bold"),
            fg="#F8FAFC",
            bg="#172554",
            anchor="e",
        )
        self._lbl_panel_blank_status.pack(anchor="e")

        self._btn_panel_blank = tk.Button(
            blank_right,
            text="Confirmar Branco",
            font=("Segoe UI", 8, "bold"),
            fg="#0F172A",
            bg="#F8FAFC",
            activebackground="#E2E8F0",
            activeforeground="#0F172A",
            bd=0,
            padx=10,
            pady=3,
            cursor="hand2",
            command=self._confirm_blank_reset,
        )
        self._btn_panel_blank.pack(anchor="e", pady=(3, 0))
        self._blank_card_frame = blank_card

        # Card Direito: Sensor (Inno/Texas), Combine e Opções
        sensor_card = tk.Frame(grid_frame, bg="#111827", padx=14, pady=10, highlightbackground="#1E293B", highlightthickness=1)
        sensor_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        sensor_card.columnconfigure(1, weight=1)

        tk.Label(
            sensor_card,
            text="Regras do Sensor e Arquivos Extras",
            font=("Segoe UI", 10, "bold"),
            fg="#F8FAFC",
            bg="#111827",
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        tk.Label(sensor_card, text="Modelo do sensor:", font=("Segoe UI", 9), fg="#CBD5E1", bg="#111827").grid(
            row=1, column=0, sticky="w"
        )
        files_row = tk.Frame(sensor_card, bg="#111827")
        files_row.grid(row=1, column=1, sticky="ew", padx=(6, 0))

        for val, text in (
            ("inno", "Inno (7)"),
            ("texas", "Texas (6)"),
            ("both", "6 a 7"),
            ("custom", "Outro"),
        ):
            tk.Radiobutton(
                files_row,
                text=text,
                variable=self.var_files_mode,
                value=val,
                bg="#111827",
                fg="#E2E8F0",
                selectcolor="#0F172A",
                activebackground="#111827",
                activeforeground="#FFFFFF",
                font=("Segoe UI", 9),
                command=self._update_custom_bounds_state,
            ).pack(side="left", padx=(0, 4))

        self._custom_bounds_frame = tk.Frame(files_row, bg="#111827")
        self._custom_bounds_frame.pack(side="left")
        self._spin_min = tk.Spinbox(
            self._custom_bounds_frame,
            from_=1,
            to=30,
            width=3,
            textvariable=self.var_custom_min,
            bg="#0F172A",
            fg="#F8FAFC",
            buttonbackground="#1E293B",
            relief="flat",
        )
        self._spin_min.pack(side="left")
        tk.Label(self._custom_bounds_frame, text="a", fg="#94A3B8", bg="#111827").pack(side="left", padx=2)
        self._spin_max = tk.Spinbox(
            self._custom_bounds_frame,
            from_=1,
            to=30,
            width=3,
            textvariable=self.var_custom_max,
            bg="#0F172A",
            fg="#F8FAFC",
            buttonbackground="#1E293B",
            relief="flat",
        )
        self._spin_max.pack(side="left")

        tk.Label(sensor_card, text="Alertar extras (vírgula):", font=("Segoe UI", 9), fg="#CBD5E1", bg="#111827").grid(
            row=2, column=0, sticky="w", pady=(8, 0)
        )
        tk.Entry(
            sensor_card,
            textvariable=self.var_extra_kw,
            width=24,
            font=("Segoe UI", 9),
            bg="#0F172A",
            fg="#FCA5A5",
            insertbackground="#F8FAFC",
            relief="flat",
            highlightbackground="#334155",
            highlightthickness=1,
        ).grid(row=2, column=1, sticky="ew", padx=(6, 0), pady=(8, 0), ipady=3)

        opts_box = tk.Frame(sensor_card, bg="#111827")
        opts_box.grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))

        for var, label in (
            (self.var_filter_start, "Ignorar amostras anteriores ao início do lote"),
            (self.var_only_new, "Contar apenas arquivos novos após ligar / Reset"),
            (self.var_warn_unrec, "Alertar arquivos não identificados na pasta"),
            (self.var_sound, "Emitir som ao detectar erro"),
        ):
            tk.Checkbutton(
                opts_box,
                text=label,
                variable=var,
                bg="#111827",
                fg="#CBD5E1",
                selectcolor="#0F172A",
                activebackground="#111827",
                activeforeground="#FFFFFF",
                font=("Segoe UI", 9),
            ).pack(anchor="w")

        # 3) Cartões de resumo em tempo real
        cards_row = tk.Frame(self, bg="#0B1120", padx=16, pady=4)
        cards_row.pack(fill="x")
        for col in range(5):
            cards_row.columnconfigure(col, weight=1)

        self._card_prev_val = self._create_stat_card(cards_row, 0, "ANTERIOR", "-", "#E2E8F0")
        self._card_curr_val = self._create_stat_card(cards_row, 1, "ATUAL", "-", "#4ADE80")
        self._card_files_val = self._create_stat_card(cards_row, 2, "ARQUIVOS NA PASTA", "0", "#38BDF8")
        self._card_total_val = self._create_stat_card(cards_row, 3, "TOTAL AMOSTRAS", "0", "#E2E8F0")
        self._card_alert_val = self._create_stat_card(cards_row, 4, "ALERTAS", "0", "#4ADE80")

        # 4) Painel inferior: Alertas + Tabela da sequência
        bottom = tk.Frame(self, bg="#0B1120", padx=16, pady=8)
        bottom.pack(fill="both", expand=True)
        bottom.columnconfigure(0, weight=2)
        bottom.columnconfigure(1, weight=3)
        bottom.rowconfigure(0, weight=1)

        # Lista de alertas
        alerts_panel = tk.Frame(bottom, bg="#111827", padx=12, pady=10, highlightbackground="#1E293B", highlightthickness=1)
        alerts_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        alerts_header = tk.Frame(alerts_panel, bg="#111827")
        alerts_header.pack(fill="x", pady=(0, 6))

        tk.Label(
            alerts_header,
            text="Alertas e Verificações",
            font=("Segoe UI", 10, "bold"),
            fg="#F8FAFC",
            bg="#111827",
        ).pack(side="left")

        self._btn_panel_fix = tk.Button(
            alerts_header,
            text="Corrigir",
            font=("Segoe UI", 8, "bold"),
            fg="#FFFFFF",
            disabledforeground="#64748B",
            bg="#1E293B",
            activebackground="#15803D",
            activeforeground="#FFFFFF",
            bd=0,
            padx=10,
            pady=3,
            cursor="hand2",
            state="disabled",
            command=self._correct_sequence_from_folder,
        )
        self._btn_panel_fix.pack(side="right", padx=(4, 0))

        self._btn_panel_repeat = tk.Button(
            alerts_header,
            text="Repetir",
            font=("Segoe UI", 8, "bold"),
            fg="#FFFFFF",
            disabledforeground="#64748B",
            bg="#1E293B",
            activebackground="#B91C1C",
            activeforeground="#FFFFFF",
            bd=0,
            padx=10,
            pady=3,
            cursor="hand2",
            state="disabled",
            command=self._repeat_problem_sample,
        )
        self._btn_panel_repeat.pack(side="right", padx=(4, 0))

        self._btn_panel_del_combine = tk.Button(
            alerts_header,
            text="Excluir Combine",
            font=("Segoe UI", 8, "bold"),
            fg="#FFFFFF",
            disabledforeground="#64748B",
            bg="#1E293B",
            activebackground="#B45309",
            activeforeground="#FFFFFF",
            bd=0,
            padx=8,
            pady=3,
            cursor="hand2",
            state="disabled",
            command=self._delete_combine_files,
        )
        self._btn_panel_del_combine.pack(side="right")

        self._alerts_text = tk.Text(
            alerts_panel,
            bg="#0F172A",
            fg="#E2E8F0",
            font=("Segoe UI", 9),
            relief="flat",
            wrap="word",
            state="disabled",
            padx=8,
            pady=8,
        )
        self._alerts_text.pack(fill="both", expand=True)
        self._alerts_text.tag_configure("ok", foreground="#4ADE80", font=("Segoe UI", 9, "bold"))
        self._alerts_text.tag_configure("warn", foreground="#FBBF24", font=("Segoe UI", 9, "bold"))
        self._alerts_text.tag_configure("muted", foreground="#94A3B8", font=("Segoe UI", 8))
        self._alerts_text.tag_configure("err_title", foreground="#FCA5A5", font=("Segoe UI", 9, "bold"))
        self._alerts_text.tag_configure("err_body", foreground="#FEE2E2", font=("Segoe UI", 9))

        # Tabela de amostras
        table_panel = tk.Frame(bottom, bg="#111827", padx=12, pady=10, highlightbackground="#1E293B", highlightthickness=1)
        table_panel.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        tk.Label(
            table_panel,
            text="Sequência Detectada na Pasta",
            font=("Segoe UI", 10, "bold"),
            fg="#F8FAFC",
            bg="#111827",
        ).pack(anchor="w", pady=(0, 6))

        tree_wrap = tk.Frame(table_panel, bg="#111827")
        tree_wrap.pack(fill="both", expand=True)

        self._tree = ttk.Treeview(
            tree_wrap,
            columns=("sample", "count", "status", "note"),
            show="headings",
            style="Dark.Treeview",
        )
        self._tree.heading("sample", text="Amostra")
        self._tree.heading("count", text="Arquivos")
        self._tree.heading("status", text="Status")
        self._tree.heading("note", text="Detalhes")
        self._tree.column("sample", width=110, anchor="center")
        self._tree.column("count", width=80, anchor="center")
        self._tree.column("status", width=120, anchor="center")
        self._tree.column("note", width=220, anchor="w")

        vsb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=vsb.set)
        self._tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self._tree.tag_configure("ok", foreground="#4ADE80")
        self._tree.tag_configure("in_progress", foreground="#38BDF8")
        self._tree.tag_configure("error", foreground="#FCA5A5", background="#450A0A")

        # Barra de rodapé
        self._lbl_footer = tk.Label(
            self,
            text="Pronto. Selecione a pasta, defina o início do lote e ligue o botão ON/OFF.",
            font=("Segoe UI", 8),
            fg="#94A3B8",
            bg="#0F172A",
            anchor="w",
            padx=16,
            pady=5,
        )
        self._lbl_footer.pack(fill="x")

    def _create_stat_card(
        self,
        parent: tk.Misc,
        col: int,
        title: str,
        initial: str,
        value_color: str,
    ) -> tk.Label:
        padx = (0, 6) if col < 4 else (0, 0)
        card = tk.Frame(parent, bg="#111827", padx=12, pady=8, highlightbackground="#1E293B", highlightthickness=1)
        card.grid(row=0, column=col, sticky="ew", padx=padx)

        tk.Label(card, text=title, font=("Segoe UI", 8, "bold"), fg="#94A3B8", bg="#111827", anchor="w").pack(fill="x")
        lbl = tk.Label(card, text=initial, font=("Segoe UI", 17, "bold"), fg=value_color, bg="#111827", anchor="w")
        lbl.pack(fill="x")
        return lbl

    def _clean_folder_str(self) -> str:
        return self.var_folder.get().strip().strip('"').strip("'")

    def _on_ext_combo_change(self, _event: tk.Event) -> None:
        raw = self._combo_ext.get()
        mode = raw.split(" - ", 1)[0].strip()
        self.var_extraction_mode.set(mode)

    def _update_custom_bounds_state(self) -> None:
        is_custom = self.var_files_mode.get() == "custom"
        state = "normal" if is_custom else "disabled"
        self._spin_min.configure(state=state)
        self._spin_max.configure(state=state)

    def _update_verification_mode_state(self) -> None:
        is_seq = self.var_verif_mode.get() == "sequential"
        seq_state = "normal" if is_seq else "disabled"
        self._entry_start.configure(state=seq_state)
        self._entry_end.configure(state=seq_state)
        self._radio_step_up.configure(state=seq_state)
        self._radio_step_down.configure(state=seq_state)

    def _current_settings(self) -> AppSettings:
        try:
            c_min = int(self.var_custom_min.get())
        except (tk.TclError, ValueError):
            c_min = 6
        try:
            c_max = int(self.var_custom_max.get())
        except (tk.TclError, ValueError):
            c_max = max(c_min, 7)

        self._settings.folder_path = self._clean_folder_str()
        self._settings.verification_mode = self.var_verif_mode.get()
        self._settings.start_sample = self.var_start.get().strip()
        self._settings.end_sample = self.var_end.get().strip()
        self._settings.batch_prefix = self.var_prefix.get().strip()
        self._settings.step = int(self.var_step.get())
        self._settings.files_per_sample_mode = self.var_files_mode.get()
        self._settings.custom_min_files = max(1, c_min)
        self._settings.custom_max_files = max(self._settings.custom_min_files, c_max)
        self._settings.extra_keywords = self.var_extra_kw.get().strip()
        self._settings.extraction_mode = self.var_extraction_mode.get()
        self._settings.filter_from_batch_start = bool(self.var_filter_start.get())
        self._settings.only_new_files_mode = bool(self.var_only_new.get())
        self._settings.warn_unrecognized = bool(self.var_warn_unrec.get())
        self._settings.sound_alert = bool(self.var_sound.get())
        self._settings.blank_interval_samples = self._read_blank_interval()
        self._settings.blank_baseline_completed = self._blank_baseline_completed
        self._settings.blank_baseline_folder = self._clean_folder_str()
        return self._settings

    def _read_blank_interval(self) -> int:
        try:
            return max(0, int(self.var_blank_interval.get()))
        except (tk.TclError, ValueError):
            return 15

    def _current_blank_counts(self) -> tuple[int, int, int, int]:
        interval = self._read_blank_interval()
        completed_count = self._last_result.completed_samples if self._last_result is not None else 0
        since_blank, remaining, adjusted_base = compute_blank_progress(
            completed_count, interval, self._blank_baseline_completed
        )
        self._blank_baseline_completed = adjusted_base
        return (interval, completed_count, since_blank, remaining)

    def _on_blank_interval_changed(self, _event: tk.Event | None = None) -> None:
        self._refresh_blank_ui_only()

    def _notify_blank_limit(self, interval: int, remaining: int) -> None:
        """Toca som e treme a caixa uma única vez quando o Branco atinge o limite."""
        if remaining > 0 or interval <= 0:
            self._blank_alerted = False
            return
        if not blank_limit_reached(interval, remaining, self._blank_alerted):
            return
        self._blank_alerted = True
        if self.var_sound.get() and self._toggle.is_on:
            _play_alert_sound()
        if self._floating is not None and self._floating.winfo_exists():
            self._floating.trigger_shake()

    def _refresh_blank_ui_only(self) -> None:
        interval, _, since_blank, remaining = self._current_blank_counts()
        if remaining > 0 or interval <= 0:
            self._blank_alerted = False
        self._update_panel_blank_card(interval, since_blank, remaining)
        if self._floating is not None and self._floating.winfo_exists():
            self._floating._blank_interval = interval
            self._floating._blank_since = since_blank
            self._floating._blank_remaining = remaining
            self._floating._update_blank_display()

    def _update_panel_blank_card(self, interval: int, since_blank: int, remaining: int) -> None:
        if interval <= 0:
            self._lbl_panel_blank_status.configure(text="Desativado", fg="#64748B")
            self._btn_panel_blank.configure(state="disabled", bg="#1E293B", fg="#64748B")
            return
        if remaining <= 0:
            self._lbl_panel_blank_status.configure(
                text=f"FAZER BRANCO! ({since_blank}/{interval})",
                fg="#FBBF24",
            )
            self._btn_panel_blank.configure(state="normal", bg="#FDE047", fg="#78350F")
        else:
            self._lbl_panel_blank_status.configure(
                text=f"Faltam: {remaining} ({since_blank}/{interval})",
                fg="#CBD5E1",
            )
            self._btn_panel_blank.configure(state="normal", bg="#F8FAFC", fg="#0F172A")

    def _build_analysis_config(self, check_batch_end: bool = False) -> AnalysisConfig:
        settings = self._current_settings()
        is_automatic = settings.verification_mode == "automatic"
        spec = None
        if not is_automatic:
            spec = parse_sequence_spec(
                start_text=settings.start_sample,
                step=settings.step,
                batch_prefix=settings.batch_prefix,
                end_text=settings.end_sample,
            )
        min_f, max_f = settings.resolve_file_bounds()
        mode: ExtractionMode = settings.extraction_mode  # type: ignore[assignment]
        return AnalysisConfig(
            spec=spec,
            sequence_mode="automatic" if is_automatic else "sequential",
            batch_prefix=settings.batch_prefix,
            min_files_per_sample=min_f,
            max_files_per_sample=max_f,
            extra_keywords=settings.resolve_extra_keywords(),
            extraction_mode=mode,
            filter_from_batch_start=settings.filter_from_batch_start,
            warn_unrecognized=settings.warn_unrecognized,
            check_batch_end=check_batch_end,
            stale_incomplete_seconds=None if check_batch_end else 12.0,
            ignored_filenames=self._ignored_baseline if settings.only_new_files_mode else frozenset(),
            corrected_filenames=self._corrected_files,
        )

    def _save_current_settings(self) -> None:
        save_settings(self._current_settings(), self._config_path)

    def _browse_folder(self) -> None:
        initial = self._clean_folder_str() or str(Path.home())
        chosen = filedialog.askdirectory(initialdir=initial, title="Selecione a pasta onde os arquivos são salvos")
        if not chosen:
            return
        self.var_folder.set(chosen)
        self._save_current_settings()
        if self._toggle.is_on:
            self._restart_watcher()
            self._run_analysis_and_update()

    def _snapshot_folder_filenames(self, folder: Path) -> frozenset[str]:
        if not folder.exists() or not folder.is_dir():
            return frozenset()
        return frozenset(
            item.name
            for item in folder.iterdir()
            if item.is_file() and item.suffix.lower() in SUPPORTED_EXTENSIONS
        )

    def _handle_toggle(self, is_on: bool) -> None:
        if is_on:
            folder_str = self._clean_folder_str()
            folder_path = Path(folder_str)
            if not folder_str or not folder_path.exists() or not folder_path.is_dir():
                self._toggle.set_state(False, notify=False)
                self._set_footer("Selecione uma pasta válida antes de ligar o monitoramento.", is_error=True)
                return

            try:
                self._build_analysis_config()
            except ValueError as exc:
                self._toggle.set_state(False, notify=False)
                self._set_footer(str(exc), is_error=True)
                return

            settings = self._current_settings()
            self._save_current_settings()
            if settings.only_new_files_mode:
                self._ignored_baseline = self._snapshot_folder_filenames(folder_path)
            else:
                self._ignored_baseline = frozenset()

            self._corrected_files = frozenset()
            self._floating_muted_alerts.clear()
            self._just_corrected = False
            self._last_alert_signature = ()
            self._ensure_floating_widget()
            self._restart_watcher()
            self._run_analysis_and_update()
            self._set_footer(f"Monitoramento automático ATIVO em: {folder_path}", is_error=False)
        else:
            self._stop_watcher()
            self._close_floating_widget()
            self._save_current_settings()
            self._set_footer("Monitoramento desligado (OFF).", is_error=False)

    def _handle_reset(self) -> None:
        dialog = ConfirmResetDialog(self)
        if not dialog.confirmed:
            return

        folder_path = Path(self._clean_folder_str())
        settings = self._current_settings()
        if settings.only_new_files_mode and folder_path.exists():
            self._ignored_baseline = self._snapshot_folder_filenames(folder_path)
        else:
            self._ignored_baseline = frozenset()

        self._corrected_files = frozenset()
        self._floating_muted_alerts.clear()
        self._just_corrected = False
        self._last_alert_signature = ()
        self._last_result = None
        self._blank_baseline_completed = 0
        self._save_current_settings()

        if self._toggle.is_on:
            self._run_analysis_and_update()
        else:
            self._clear_display()

        self._set_footer("Contagem e alertas resetados.", is_error=False)

    def _verify_once_manual(self) -> None:
        folder_str = self._clean_folder_str()
        folder_path = Path(folder_str)
        if not folder_str or not folder_path.exists() or not folder_path.is_dir():
            self._set_footer("Selecione ou cole uma pasta válida antes de verificar.", is_error=True)
            return
        try:
            self._build_analysis_config(check_batch_end=True)
        except ValueError as exc:
            self._set_footer(str(exc), is_error=True)
            return
        self._corrected_files = frozenset()
        self._floating_muted_alerts.clear()
        self._just_corrected = False
        self._last_alert_signature = ()
        self._save_current_settings()
        self._run_analysis_and_update(check_batch_end=True)

    def _restart_watcher(self) -> None:
        self._stop_watcher()
        folder = Path(self._clean_folder_str())
        if not folder.exists():
            return
        self._dirty_event.clear()
        self._watcher = FolderWatcher(
            folder=folder,
            on_change=self._on_watcher_thread_change,
            poll_interval=1.0,
        )
        self._watcher.start()

    def _stop_watcher(self) -> None:
        if self._watcher is not None:
            self._watcher.stop()
            self._watcher = None
        self._dirty_event.clear()

    def _on_watcher_thread_change(self) -> None:
        # Apenas sinaliza o evento thread-safe; a thread principal consome no _poll_watcher_signal
        self._dirty_event.set()

    def _poll_watcher_signal(self) -> None:
        try:
            now_mono = time.monotonic()
            if self._dirty_event.is_set():
                self._dirty_event.clear()
                if self._toggle.is_on:
                    self._last_pending_refresh_mono = now_mono
                    self._run_analysis_and_update()
            elif (
                self._toggle.is_on
                and self._last_result is not None
                and self._last_result.has_in_progress
                and (now_mono - self._last_pending_refresh_mono) >= 1.0
            ):
                self._last_pending_refresh_mono = now_mono
                self._run_analysis_and_update()
        finally:
            if self.winfo_exists():
                self._poll_after_id = self.after(120, self._poll_watcher_signal)

    def _ensure_floating_widget(self) -> None:
        if self._floating is not None and self._floating.winfo_exists():
            self._floating.deiconify()
            self._floating.lift()
            return
        self._floating = FloatingMonitorWidget(
            master=self,
            on_open_main=self._focus_main_window,
            on_position_changed=self._save_floating_position,
            on_correct_sequence=self._correct_sequence_from_folder,
            on_delete_combine=self._delete_combine_files,
            on_repeat_sample=self._repeat_problem_sample,
            on_confirm_blank=self._confirm_blank_reset,
            on_reset_blank_ok=self._reset_blank_direct,
            initial_x=self._settings.floating_x,
            initial_y=self._settings.floating_y,
        )

    def _close_floating_widget(self) -> None:
        if self._floating is not None:
            try:
                if self._floating.winfo_exists():
                    self._floating.destroy()
            except tk.TclError:
                pass
            self._floating = None

    def _save_floating_position(self, x: int, y: int) -> None:
        self._settings.floating_x = x
        self._settings.floating_y = y
        self._save_current_settings()

    def _focus_main_window(self) -> None:
        self.deiconify()
        self.lift()
        self.focus_force()

    def _correct_sequence_from_folder(self) -> None:
        """Reanalisa toda a pasta pela ordem dos nomes; se restar erro, mostra só no Painel."""
        folder_path = Path(self._clean_folder_str())
        if folder_path.exists() and folder_path.is_dir():
            self._corrected_files = self._snapshot_folder_filenames(folder_path)
        elif self._last_result is not None:
            self._corrected_files = self._last_result.all_seen_filenames

        try:
            cfg = self._build_analysis_config(check_batch_end=self._last_check_batch_end)
        except ValueError as exc:
            self._set_footer(str(exc), is_error=True)
            return

        result = analyze_folder(self._clean_folder_str(), cfg)
        self._floating_muted_alerts = {(a.kind, a.detail) for a in result.alerts}
        self._just_corrected = len(result.alerts) == 0
        self._last_alert_signature = ()
        self._last_result = result
        self._render_result(result, cfg)

        if result.alerts:
            self._set_footer(
                f"Releitura feita: {len(result.alerts)} erro(s) restante(s) exibido(s) no Painel.",
                is_error=True,
            )
        else:
            self._set_footer(
                f"Sequência corrigida! {result.completed_samples} amostra(s) concluída(s) e "
                f"{len(result.all_seen_filenames)} arquivo(s). Parou em: {result.current_sample}.",
                is_error=False,
            )

    def _repeat_problem_sample(self, confirm_override: bool | None = None) -> None:
        """Exclui (envia para a Lixeira) os arquivos de amostra com quantidade errada após Sim/Não."""
        if self._last_result is None or not self._last_result.problem_samples:
            return
        if self._last_result.extra_flagged_files:
            self._set_footer(
                "Exclua primeiro o(s) arquivo(s) combine; depois use Repetir.",
                is_error=True,
            )
            return
        target = self._last_result.problem_samples[-1]
        if confirm_override is None:
            dialog = ConfirmRepeatDialog(
                self,
                sample_id=target.display_id,
                file_count=target.file_count,
                expected_label=self._last_result.expected_label,
            )
            confirmed = dialog.confirmed
        else:
            confirmed = confirm_override

        if not confirmed:
            return

        folder = Path(self._clean_folder_str())
        removed = 0
        removed_names: set[str] = set()
        for filename in target.files:
            if _move_to_recycle_bin(folder / filename):
                removed += 1
                removed_names.add(filename)

        if removed_names:
            self._corrected_files = frozenset(
                f for f in self._corrected_files if f not in removed_names
            )
        self._floating_muted_alerts = {
            key
            for key in self._floating_muted_alerts
            if target.display_id not in key[1]
        }
        self._run_analysis_and_update(check_batch_end=self._last_check_batch_end)
        self._set_footer(
            f"Amostra {target.display_id} ({removed} arquivo(s)) removida para refazer a leitura.",
            is_error=False,
        )

    def _delete_combine_files(self, confirm_override: bool | None = None) -> None:
        """Após Sim/Não, move os arquivos extras (combine/combined) para a Lixeira e reanalisa."""
        if self._last_result is None or not self._last_result.extra_flagged_files:
            return
        if confirm_override is None:
            dialog = ConfirmCombineDialog(self, self._last_result.extra_flagged_files)
            confirmed = dialog.confirmed
        else:
            confirmed = confirm_override
        if not confirmed:
            return
        folder = Path(self._clean_folder_str())
        removed = 0
        for filename in self._last_result.extra_flagged_files:
            if _move_to_recycle_bin(folder / filename):
                removed += 1
        self._floating_muted_alerts = {
            key for key in self._floating_muted_alerts if key[0] != "combine"
        }
        self._run_analysis_and_update(check_batch_end=self._last_check_batch_end)
        self._set_footer(
            f"{removed} arquivo(s) combine excluído(s) (enviado(s) para a Lixeira).",
            is_error=False,
        )

    def _confirm_blank_reset(self, confirm_override: bool | None = None) -> None:
        """Pede confirmação Sim/Não e reinicia a contagem regressiva do próximo Branco."""
        interval, completed_count, since_blank, _ = self._current_blank_counts()
        if interval <= 0:
            return
        if confirm_override is None:
            dialog = ConfirmBlankDialog(self, since_blank=since_blank, interval=interval)
            confirmed = dialog.confirmed
        else:
            confirmed = confirm_override

        if not confirmed:
            return

        self._blank_baseline_completed = completed_count
        self._save_current_settings()
        self._refresh_blank_ui_only()
        self._set_footer(
            f"Branco confirmado! Contagem reiniciada para {interval} amostra(s).",
            is_error=False,
        )

    def _reset_blank_direct(self) -> None:
        """Reinicia em 1 clique a contagem do próximo Branco ao apertar OK na caixa flutuante."""
        interval, completed_count, _, _ = self._current_blank_counts()
        if interval <= 0:
            return
        self._blank_baseline_completed = completed_count
        self._save_current_settings()
        self._refresh_blank_ui_only()
        self._set_footer(
            f"Branco realizado (OK)! Contagem reiniciada para {interval} amostra(s).",
            is_error=False,
        )

    def _run_analysis_and_update(self, check_batch_end: bool = False) -> None:
        try:
            cfg = self._build_analysis_config(check_batch_end=check_batch_end)
        except ValueError as exc:
            self._set_footer(str(exc), is_error=True)
            return

        self._just_corrected = False
        self._last_check_batch_end = check_batch_end
        folder = self._clean_folder_str()
        result = analyze_folder(folder, cfg)
        self._last_result = result
        self._render_result(result, cfg)

    def _render_result(self, result: AnalysisResult, cfg: AnalysisConfig | None = None) -> None:
        panel_alerts = list(result.alerts)
        floating_alerts = [
            a for a in result.alerts if (a.kind, a.detail) not in self._floating_muted_alerts
        ]
        muted_count = len(panel_alerts) - len(floating_alerts)
        panel_has_error = len(panel_alerts) > 0
        floating_has_error = len(floating_alerts) > 0
        total_extra_count = len(result.extra_flagged_files)
        floating_extra_count = sum(1 for a in floating_alerts if a.kind == "combine")
        total_folder_files = len(result.all_seen_filenames)
        completed_count = result.completed_samples
        blank_interval = self._read_blank_interval()
        blank_since, blank_remaining, adjusted_base = compute_blank_progress(
            completed_count, blank_interval, self._blank_baseline_completed
        )
        self._blank_baseline_completed = adjusted_base
        self._update_panel_blank_card(blank_interval, blank_since, blank_remaining)
        has_repeat_problem = len(result.problem_samples) > 0
        pending_sample = result.current_in_progress_sample
        is_pending = (not panel_has_error) and (pending_sample is not None)
        floating_repeat_problem = has_repeat_problem and any(
            a.kind in ("incomplete", "repetition") for a in floating_alerts
        )

        self._card_prev_val.configure(text=result.previous_sample)
        self._card_curr_val.configure(
            text=result.current_sample,
            fg="#FCA5A5" if panel_has_error else ("#FBBF24" if is_pending else "#4ADE80"),
        )
        self._card_files_val.configure(
            text=str(total_folder_files),
            fg="#FCA5A5" if total_extra_count > 0 else "#38BDF8",
        )
        self._card_total_val.configure(text=str(completed_count))
        self._card_alert_val.configure(
            text=str(len(panel_alerts)),
            fg="#FCA5A5" if panel_has_error else "#4ADE80",
        )

        self._btn_panel_fix.configure(
            state="normal" if panel_has_error else "disabled",
            bg="#16A34A" if panel_has_error else "#1E293B",
        )
        repeat_enabled = has_repeat_problem and total_extra_count == 0
        self._btn_panel_repeat.configure(
            state="normal" if repeat_enabled else "disabled",
            bg="#DC2626" if repeat_enabled else "#1E293B",
        )
        self._btn_panel_del_combine.configure(
            state="normal" if total_extra_count > 0 else "disabled",
            bg="#D97706" if total_extra_count > 0 else "#1E293B",
            text=f"Excluir Combine ({total_extra_count})" if total_extra_count > 0 else "Excluir Combine",
        )

        # Renderiza alertas no Painel principal (sempre visíveis enquanto houver erro real na pasta)
        self._alerts_text.configure(state="normal")
        self._alerts_text.delete("1.0", "end")
        if not panel_alerts:
            if is_pending and pending_sample is not None:
                self._alerts_text.insert("end", "AGUARDANDO CONCLUSÃO DA AMOSTRA ATUAL\n", "warn")
                self._alerts_text.insert(
                    "end",
                    f"Amostra {pending_sample.display_id} está em "
                    f"{pending_sample.file_count}/{result.expected_label} arquivo(s) — aguardando completar "
                    f"(ou alerta automático após inatividade).\n"
                    f"Concluídas: {completed_count} | Arquivos na pasta: {total_folder_files}\n",
                )
            else:
                self._alerts_text.insert("end", "SEQUÊNCIA CORRETA\n", "ok")
                if result.total_samples == 0:
                    self._alerts_text.insert(
                        "end",
                        f"Nenhuma amostra do lote encontrada ainda.\n"
                        f"Total de arquivos na pasta: {total_folder_files}\n"
                        f"Arquivos ignorados de lotes anteriores: {result.ignored_prior_files}\n",
                    )
                else:
                    self._alerts_text.insert(
                        "end",
                        f"{completed_count} amostra(s) concluída(s) e {result.total_sample_files} arquivo(s) "
                        f"sem pendências.\n"
                        f"Total de arquivos na pasta: {total_folder_files} | "
                        f"Parou em: {result.current_sample} | "
                        f"Ignorados anteriores: {result.ignored_prior_files}\n",
                    )
        else:
            if total_extra_count > 0:
                self._alerts_text.insert(
                    "end",
                    f"ARQUIVOS EXTRAS (COMBINE) ENCONTRADOS: {total_extra_count}\n\n",
                    "err_title",
                )
            for idx, alert in enumerate(panel_alerts, start=1):
                self._alerts_text.insert("end", f"{idx}. {alert.title}\n", "err_title")
                self._alerts_text.insert("end", f"   {alert.detail}\n\n", "err_body")
            if muted_count > 0:
                self._alerts_text.insert(
                    "end",
                    "(Erro mantido no Painel; caixa flutuante liberada em verde após Corrigir)\n",
                    "muted",
                )
        self._alerts_text.configure(state="disabled")

        # Renderiza tabela (mostra mais recentes no topo para fácil leitura)
        for row_id in self._tree.get_children():
            self._tree.delete(row_id)

        status_labels = {
            "ok": "OK",
            "in_progress": "Em andamento",
            "incomplete": "Incompleta",
            "repeated": "REPETIDA",
            "out_of_order": "FORA DE ORDEM",
        }
        for rec in reversed(result.samples):
            tag = "ok"
            if rec.status == "in_progress":
                tag = "in_progress"
            elif rec.status in ("incomplete", "repeated", "out_of_order"):
                tag = "error"
            self._tree.insert(
                "",
                "end",
                values=(
                    rec.display_id,
                    f"{rec.file_count}/{result.expected_label}",
                    status_labels.get(rec.status, rec.status),
                    rec.note,
                ),
                tags=(tag,),
            )

        # Atualiza widget flutuante se ligado (considera apenas erros não movidos para o Painel)
        alert_sig = tuple((a.kind, a.detail) for a in floating_alerts)
        new_error_occurred = bool(alert_sig) and alert_sig != self._last_alert_signature
        self._last_alert_signature = alert_sig

        batch_complete = (
            not panel_has_error
            and cfg is not None
            and cfg.sequence_mode == "sequential"
            and cfg.spec is not None
            and cfg.spec.end_index is not None
            and bool(result.samples)
            and result.samples[-1].index == cfg.spec.end_index
            and result.samples[-1].status == "ok"
        )

        is_auto_mode = cfg is not None and cfg.sequence_mode == "automatic"
        ok_prefix = "AUTOMÁTICO" if is_auto_mode else "EM SEQUÊNCIA"

        show_fix_button = (
            floating_has_error
            and floating_extra_count == 0
            and any(
                a.kind in ("sequence_break", "unrecognized")
                or (a.kind == "repetition" and not is_auto_mode)
                for a in floating_alerts
            )
        )

        if self._floating is not None and self._floating.winfo_exists():
            if floating_has_error:
                if floating_extra_count > 0:
                    noun = "EXTRA" if floating_extra_count == 1 else "EXTRAS"
                    status_text = f"ERRO: {floating_extra_count} ARQ. {noun} (COMBINE)"
                else:
                    status_text = f"ERRO: {floating_alerts[0].title.upper()}"
            elif muted_count > 0:
                status_text = f"ERRO NO PAINEL ({muted_count}) • {completed_count} CONCL."
            elif self._just_corrected:
                status_text = f"CORRIGIDO • {completed_count} CONCL. ({total_folder_files} ARQS)"
            elif batch_complete:
                status_text = f"LOTE COMPLETO • {completed_count} CONCLUÍDA(S)"
            elif is_pending and pending_sample is not None:
                status_text = (
                    f"LENDO {pending_sample.display_id} "
                    f"({pending_sample.file_count}/{result.expected_label}) • AGUARDANDO..."
                )
            elif result.total_samples == 0:
                status_text = f"{ok_prefix} • AGUARDANDO ARQUIVOS"
            else:
                status_text = f"{ok_prefix} • {completed_count} CONCLUÍDA(S)"

            self._floating.update_state(
                current_sample=result.current_sample,
                previous_sample=result.previous_sample,
                file_count=result.current_file_count,
                expected_label=result.expected_label,
                total_folder_files=total_folder_files,
                has_error=floating_has_error,
                extra_count=floating_extra_count,
                status_text=status_text,
                has_repeat_problem=floating_repeat_problem,
                show_fix_button=show_fix_button,
                is_pending=is_pending,
                blank_interval=blank_interval,
                blank_since=blank_since,
                blank_remaining=blank_remaining,
                force_shake=new_error_occurred,
            )

        if new_error_occurred and self.var_sound.get() and self._toggle.is_on:
            _play_alert_sound()
        self._notify_blank_limit(blank_interval, blank_remaining)

        if floating_has_error:
            combine_first = [a for a in floating_alerts if a.kind == "combine"]
            first_msg = combine_first[0].detail if combine_first else floating_alerts[0].detail
            self._set_footer(f"ALERTA: {first_msg}", is_error=True)
        elif panel_has_error:
            self._set_footer(f"PAINEL: {panel_alerts[0].detail}", is_error=True)
        elif is_pending and pending_sample is not None:
            self._set_footer(
                f"Aguardando {pending_sample.display_id} "
                f"({pending_sample.file_count}/{result.expected_label}) • "
                f"Concluídas: {completed_count} | Arquivos na pasta: {total_folder_files}",
                is_error=False,
            )
        else:
            self._set_footer(
                f"{ok_prefix} OK • Atual: {result.current_sample} | Anterior: {result.previous_sample} | "
                f"Concluídas: {completed_count} | Arquivos na pasta: {total_folder_files}",
                is_error=False,
            )

    def _clear_display(self) -> None:
        self._card_prev_val.configure(text="-")
        self._card_curr_val.configure(text="-", fg="#4ADE80")
        self._card_files_val.configure(text="0", fg="#38BDF8")
        self._card_total_val.configure(text="0")
        self._card_alert_val.configure(text="0", fg="#4ADE80")
        self._btn_panel_fix.configure(state="disabled", bg="#1E293B")
        self._btn_panel_repeat.configure(state="disabled", bg="#1E293B")
        self._btn_panel_del_combine.configure(state="disabled", bg="#1E293B", text="Excluir Combine")

        self._alerts_text.configure(state="normal")
        self._alerts_text.delete("1.0", "end")
        self._alerts_text.insert("end", "Contagem resetada. Ligue o botão ON/OFF para iniciar.", "ok")
        self._alerts_text.configure(state="disabled")

        for row_id in self._tree.get_children():
            self._tree.delete(row_id)

        self._refresh_blank_ui_only()

    def _set_footer(self, msg: str, is_error: bool) -> None:
        self._lbl_footer.configure(
            text=msg,
            fg="#FCA5A5" if is_error else "#94A3B8",
        )

    def _on_close(self) -> None:
        if self._poll_after_id is not None:
            try:
                self.after_cancel(self._poll_after_id)
            except tk.TclError:
                pass
            self._poll_after_id = None
        self._stop_watcher()
        self._close_floating_widget()
        self._save_current_settings()
        self.destroy()
