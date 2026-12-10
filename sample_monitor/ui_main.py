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

from .analyzer import AnalysisConfig, AnalysisResult, SampleRecord, SUPPORTED_EXTENSIONS, analyze_folder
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
from .dialogs import (
    ConfirmBlankDialog,
    ConfirmCombineDialog,
    ConfirmRepeatDialog,
    ConfirmRepeatManyDialog,
    ConfirmResetDialog,
)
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
        self._blank_baseline_folder: str = self._settings.folder_path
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
        self.var_prefix = tk.StringVar(value="")  # campo removido da tela: sem prefixo
        self.var_step = tk.IntVar(value=self._settings.step)
        if normalized_files_mode == "both":  # opção "6 a 7" removida da tela
            normalized_files_mode = "inno"
        self.var_files_mode = tk.StringVar(value=normalized_files_mode)
        self.var_custom_min = tk.IntVar(value=self._settings.custom_min_files)
        self.var_custom_max = tk.IntVar(value=self._settings.custom_max_files)
        self.var_extra_kw = tk.StringVar(value=self._settings.extra_keywords or "combine")
        self.var_extraction_mode = tk.StringVar(value=ext_mode)
        self.var_filter_start = tk.BooleanVar(value=self._settings.filter_from_batch_start)
        self.var_only_new = tk.BooleanVar(value=self._settings.only_new_files_mode)
        self.var_warn_unrec = tk.BooleanVar(value=self._settings.warn_unrecognized)
        self.var_sound = tk.BooleanVar(value=self._settings.sound_alert)
        self.var_alert_scope = tk.StringVar(value="all")  # "all" | "one" (aplicar Repetir/Ignorar a todos ou ao selecionado)
        self.var_table_filter = tk.StringVar(value="all")  # "all" | "errors"
        self._selected_alert_key: tuple[str, str] | None = None
        self._panel_alerts: list = []
        self._panel_result: AnalysisResult | None = None
        self.var_blank_interval = tk.IntVar(value=max(0, int(self._settings.blank_interval_samples)))

    # --- Paleta e ajudantes de construção -------------------------------------------------
    _BG = "#0B1120"
    _HEADER_BG = "#0F172A"
    _CARD = "#111827"
    _BORDER = "#1E293B"
    _FONT = "Segoe UI"
    _EXTRACTION_CHOICES = (("auto", "Automático"), ("first_block", "1º bloco do nome"))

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
            bordercolor="#111827",
            lightcolor="#111827",
            darkcolor="#111827",
            rowheight=28,
            font=(self._FONT, 10),
        )
        style.configure(
            "Dark.Treeview.Heading",
            background="#1E293B",
            foreground="#CBD5E1",
            font=(self._FONT, 9, "bold"),
            borderwidth=0,
            padding=(6, 5),
        )
        style.map("Dark.Treeview", background=[("selected", "#1D4ED8")], foreground=[("selected", "#FFFFFF")])

        style.configure(
            "Dark.TNotebook",
            background=self._BG,
            borderwidth=0,
            bordercolor=self._BG,
            lightcolor=self._BG,
            darkcolor=self._BG,
            tabmargins=(16, 8, 16, 0),
        )
        style.configure(
            "Dark.TNotebook.Tab",
            background="#111827",
            foreground="#94A3B8",
            font=(self._FONT, 11, "bold"),
            padding=(22, 9),
            borderwidth=0,
            bordercolor="#111827",
            lightcolor="#111827",
            darkcolor="#111827",
            focuscolor="#111827",
        )
        style.map(
            "Dark.TNotebook.Tab",
            bordercolor=[("selected", "#1E293B")],
            lightcolor=[("selected", "#1E293B")],
            darkcolor=[("selected", "#1E293B")],
            background=[("selected", "#1E293B"), ("active", "#18233A")],
            foreground=[("selected", "#F8FAFC"), ("active", "#E2E8F0")],
            focuscolor=[("selected", "#1E293B"), ("!selected", "#111827")],
        )

        style.configure(
            "Dark.TCombobox",
            fieldbackground="#0F172A",
            background="#1E293B",
            foreground="#F8FAFC",
            arrowcolor="#CBD5E1",
            bordercolor="#334155",
            lightcolor="#334155",
            darkcolor="#334155",
            selectbackground="#0F172A",
            selectforeground="#F8FAFC",
            padding=5,
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", "#0F172A")],
            foreground=[("readonly", "#F8FAFC")],
            selectbackground=[("readonly", "#0F172A")],
            selectforeground=[("readonly", "#F8FAFC")],
            arrowcolor=[("disabled", "#64748B")],
        )
        self.option_add("*TCombobox*Listbox.background", "#0F172A")
        self.option_add("*TCombobox*Listbox.foreground", "#F8FAFC")
        self.option_add("*TCombobox*Listbox.selectBackground", "#2563EB")
        self.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")
        self.option_add("*TCombobox*Listbox.font", (self._FONT, 10))

        style.configure(
            "Vertical.TScrollbar",
            background="#334155",
            troughcolor="#0F172A",
            bordercolor="#0F172A",
            lightcolor="#334155",
            darkcolor="#334155",
            arrowcolor="#CBD5E1",
        )
        style.map("Vertical.TScrollbar", background=[("active", "#475569")])

    def _lbl(
        self,
        parent: tk.Misc,
        text: str,
        size: int = 10,
        bold: bool = False,
        fg: str = "#CBD5E1",
        bg: str | None = None,
        **kw: object,
    ) -> tk.Label:
        return tk.Label(
            parent,
            text=text,
            font=(self._FONT, size, "bold" if bold else "normal"),
            fg=fg,
            bg=bg or self._CARD,
            **kw,  # type: ignore[arg-type]
        )

    def _card(self, parent: tk.Misc, bg: str | None = None, **kw: object) -> tk.Frame:
        return tk.Frame(
            parent,
            bg=bg or self._CARD,
            padx=16,
            pady=12,
            highlightbackground=self._BORDER,
            highlightthickness=1,
            **kw,  # type: ignore[arg-type]
        )

    def _entry(
        self, parent: tk.Misc, var: tk.Variable, width: int | None = None, fg: str = "#F8FAFC", bold: bool = False
    ) -> tk.Entry:
        opts: dict[str, object] = {}
        if width is not None:
            opts["width"] = width
        return tk.Entry(
            parent,
            textvariable=var,
            font=(self._FONT, 11, "bold" if bold else "normal"),
            bg="#0F172A",
            fg=fg,
            disabledbackground="#1E293B",
            disabledforeground="#64748B",
            insertbackground="#F8FAFC",
            relief="flat",
            highlightbackground="#334155",
            highlightcolor="#2563EB",
            highlightthickness=1,
            **opts,  # type: ignore[arg-type]
        )

    def _segment(
        self,
        parent: tk.Misc,
        text: str,
        var: tk.Variable,
        value: object,
        command: Callable[[], None] | None = None,
        padx: int = 14,
    ) -> tk.Radiobutton:
        """Opção de um controle segmentado (rádio em forma de botão)."""
        return tk.Radiobutton(
            parent,
            text=text,
            variable=var,
            value=value,
            indicatoron=False,
            font=(self._FONT, 10),
            fg="#F8FAFC",
            bg="#1E293B",
            selectcolor="#2563EB",
            activebackground="#334155",
            activeforeground="#FFFFFF",
            disabledforeground="#64748B",
            bd=0,
            highlightthickness=0,
            padx=padx,
            pady=6,
            cursor="hand2",
            command=command,
        )

    def _segment_group(self, parent: tk.Misc) -> tk.Frame:
        return tk.Frame(parent, bg="#334155", padx=1, pady=1)

    def _action_btn(self, parent: tk.Misc, text: str, active: str, command: Callable[[], None]) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            font=(self._FONT, 10, "bold"),
            fg="#FFFFFF",
            disabledforeground="#64748B",
            bg="#1E293B",
            activebackground=active,
            activeforeground="#FFFFFF",
            bd=0,
            padx=12,
            pady=5,
            cursor="hand2",
            state="disabled",
            command=command,
        )

    def _build_ui(self) -> None:
        self._build_header()

        # Rodapé primeiro, para nunca ser empurrado para fora da janela
        self._lbl_footer = tk.Label(
            self,
            text="Pronto. Em Configuração, escolha a pasta e o início do lote; depois ligue o monitoramento.",
            font=(self._FONT, 9),
            fg="#94A3B8",
            bg=self._HEADER_BG,
            anchor="w",
            padx=16,
            pady=6,
        )
        self._lbl_footer.pack(side="bottom", fill="x")

        self._notebook = ttk.Notebook(self, style="Dark.TNotebook")
        self._notebook.pack(fill="both", expand=True)
        self._tab_monitor = tk.Frame(self._notebook, bg=self._BG)
        self._tab_config = tk.Frame(self._notebook, bg=self._BG)
        self._notebook.add(self._tab_monitor, text="Monitor")
        self._notebook.add(self._tab_config, text="Configuração")

        self._build_monitor_tab(self._tab_monitor)
        self._build_config_tab(self._tab_config)

    def _build_header(self) -> None:
        header = tk.Frame(self, bg=self._HEADER_BG, padx=18, pady=12)
        header.pack(fill="x")

        title_box = tk.Frame(header, bg=self._HEADER_BG)
        title_box.pack(side="left", fill="y")
        tk.Label(
            title_box,
            text="Verificador e contador de amostras",
            font=(self._FONT, 16, "bold"),
            fg="#F8FAFC",
            bg=self._HEADER_BG,
        ).pack(anchor="w")
        tk.Label(
            title_box,
            text="Sequência, arquivos por amostra, extras (combine) e Branco",
            font=(self._FONT, 10),
            fg="#94A3B8",
            bg=self._HEADER_BG,
        ).pack(anchor="w")

        controls_box = tk.Frame(header, bg=self._HEADER_BG)
        controls_box.pack(side="right")

        self._btn_verify_now = tk.Button(
            controls_box,
            text="Verificar agora",
            font=(self._FONT, 10, "bold"),
            fg="#E2E8F0",
            bg="#1E293B",
            activebackground="#334155",
            activeforeground="#FFFFFF",
            bd=0,
            padx=14,
            pady=9,
            cursor="hand2",
            command=self._verify_once_manual,
        )
        self._btn_verify_now.pack(side="left", padx=(0, 8))

        self._btn_reset = tk.Button(
            controls_box,
            text="Reset",
            font=(self._FONT, 10, "bold"),
            fg="#FEF2F2",
            bg="#991B1B",
            activebackground="#DC2626",
            activeforeground="#FFFFFF",
            bd=0,
            padx=16,
            pady=9,
            cursor="hand2",
            command=self._handle_reset,
        )
        self._btn_reset.pack(side="left", padx=(0, 14))

        self._toggle = AnimatedToggle(controls_box, initial_state=False, on_toggle=self._handle_toggle)
        self._toggle.pack(side="left")

    # --- Aba Monitor ----------------------------------------------------------------------
    def _build_monitor_tab(self, tab: tk.Frame) -> None:
        wrap = tk.Frame(tab, bg=self._BG, padx=16, pady=12)
        wrap.pack(fill="both", expand=True)

        self._entry_folder_monitor = self._build_folder_card(wrap)

        cards_row = tk.Frame(wrap, bg=self._BG)
        cards_row.pack(fill="x")
        for col in range(5):
            cards_row.columnconfigure(col, weight=1, uniform="stat")
        self._card_prev_val = self._create_stat_card(cards_row, 0, "Anterior", "-", "#E2E8F0")
        self._card_curr_val = self._create_stat_card(cards_row, 1, "Atual", "-", "#4ADE80")
        self._card_files_val = self._create_stat_card(cards_row, 2, "Arquivos na pasta", "0", "#38BDF8")
        self._card_total_val = self._create_stat_card(cards_row, 3, "Total de amostras", "0", "#E2E8F0")
        self._card_alert_val = self._create_stat_card(cards_row, 4, "Alertas", "0", "#4ADE80")

        self._build_blank_strip(wrap)

        bottom = tk.Frame(wrap, bg=self._BG)
        bottom.pack(fill="both", expand=True)
        bottom.columnconfigure(0, weight=2, uniform="bottom")
        bottom.columnconfigure(1, weight=3, uniform="bottom")
        bottom.rowconfigure(0, weight=1)
        self._build_alerts_panel(bottom)
        self._build_table_panel(bottom)

    def _build_blank_strip(self, parent: tk.Misc) -> None:
        strip_bg = "#172554"
        strip = tk.Frame(
            parent, bg=strip_bg, padx=14, pady=8, highlightbackground="#93C5FD", highlightthickness=1
        )
        strip.pack(fill="x", pady=(10, 10))
        self._blank_card_frame = strip

        self._panel_blank_ball = tk.Canvas(
            strip, width=20, height=20, bg=strip_bg, highlightthickness=0, bd=0
        )
        self._panel_blank_ball.pack(side="left", padx=(0, 8))
        self._panel_blank_ball.create_oval(2, 2, 18, 18, fill="#FFFFFF", outline="#CBD5E1", width=1.5)

        self._lbl_blank_strip_title = self._lbl(strip, "Branco", 11, True, "#FFFFFF", strip_bg)
        self._lbl_blank_strip_title.pack(side="left")

        interval = max(0, int(self._settings.blank_interval_samples))
        self._lbl_panel_blank_status = self._lbl(
            strip,
            "Desativado" if interval == 0 else f"Faltam {interval} · 0 de {interval}",
            11,
            True,
            "#F8FAFC",
            strip_bg,
        )
        self._lbl_panel_blank_status.pack(side="left", padx=(14, 0))

        self._btn_panel_blank = tk.Button(
            strip,
            text="Confirmar Branco",
            font=(self._FONT, 10, "bold"),
            fg="#0F172A",
            bg="#F8FAFC",
            activebackground="#E2E8F0",
            activeforeground="#0F172A",
            disabledforeground="#64748B",
            bd=0,
            padx=14,
            pady=5,
            cursor="hand2",
            command=self._confirm_blank_reset,
        )
        self._btn_panel_blank.pack(side="right")

    def _build_alerts_panel(self, bottom: tk.Misc) -> None:
        alerts_panel = self._card(bottom)
        alerts_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        alerts_header = tk.Frame(alerts_panel, bg=self._CARD)
        alerts_header.pack(fill="x", pady=(0, 8))
        self._lbl(alerts_header, "Alertas e verificações", 11, True, "#F8FAFC").pack(side="left")
        scope_group = self._segment_group(alerts_header)
        scope_group.pack(side="right")
        for text, value in (("Todos", "all"), ("Individual", "one")):
            self._segment(
                scope_group, text, self.var_alert_scope, value, self._on_alert_scope_changed, padx=10
            ).pack(side="left", padx=(0, 1))

        actions_row = tk.Frame(alerts_panel, bg=self._CARD)
        actions_row.pack(fill="x", pady=(0, 8))
        self._btn_panel_del_combine = self._action_btn(
            actions_row, "Excluir combine", "#B45309", self._delete_combine_files
        )
        self._btn_panel_del_combine.pack(side="left")
        self._btn_panel_repeat = self._action_btn(actions_row, "Repetir", "#15803D", self._repeat_from_panel)
        self._btn_panel_repeat.pack(side="left", padx=(6, 0))
        self._btn_panel_fix = self._action_btn(actions_row, "Ignorar", "#B91C1C", self._ignore_from_panel)
        self._btn_panel_fix.pack(side="left", padx=(6, 0))

        self._alerts_text = tk.Text(
            alerts_panel,
            bg="#0F172A",
            fg="#E2E8F0",
            font=(self._FONT, 10),
            relief="flat",
            wrap="word",
            state="disabled",
            padx=10,
            pady=10,
            highlightthickness=0,
        )
        self._alerts_text.pack(fill="both", expand=True)
        self._alerts_text.tag_configure("ok", foreground="#4ADE80", font=(self._FONT, 10, "bold"))
        self._alerts_text.tag_configure("warn", foreground="#FBBF24", font=(self._FONT, 10, "bold"))
        self._alerts_text.tag_configure("muted", foreground="#94A3B8", font=(self._FONT, 9))
        self._alerts_text.tag_configure("err_title", foreground="#FCA5A5", font=(self._FONT, 10, "bold"))
        self._alerts_text.tag_configure("err_body", foreground="#FEE2E2", font=(self._FONT, 10))
        self._alerts_text.tag_configure("alert_sel", background="#1E3A5F")

    def _build_table_panel(self, bottom: tk.Misc) -> None:
        table_panel = self._card(bottom)
        table_panel.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        table_header = tk.Frame(table_panel, bg=self._CARD)
        table_header.pack(fill="x", pady=(0, 8))
        self._lbl(table_header, "Sequência detectada na pasta", 11, True, "#F8FAFC").pack(side="left")
        filter_group = self._segment_group(table_header)
        filter_group.pack(side="right")
        for text, value in (("Todas", "all"), ("Só erros", "errors")):
            self._segment(
                filter_group, text, self.var_table_filter, value, self._on_table_filter_changed, padx=10
            ).pack(side="left", padx=(0, 1))

        tree_wrap = tk.Frame(table_panel, bg=self._CARD)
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

    # --- Aba Configuração -----------------------------------------------------------------
    def _build_config_tab(self, tab: tk.Frame) -> None:
        wrap = tk.Frame(tab, bg=self._BG, padx=16, pady=12)
        wrap.pack(fill="both", expand=True)

        self._entry_folder = self._build_folder_card(wrap)

        grid_frame = tk.Frame(wrap, bg=self._BG)
        grid_frame.pack(fill="x")
        grid_frame.columnconfigure(0, weight=1, uniform="cfg_half")
        grid_frame.columnconfigure(1, weight=1, uniform="cfg_half")

        self._build_lot_card(grid_frame)
        self._build_sensor_card(grid_frame)
        self._build_blank_config_card(wrap)

    def _build_folder_card(self, parent: tk.Misc) -> tk.Entry:
        """Seletor da pasta monitorada (usado nas abas Monitor e Configuração)."""
        card = self._card(parent)
        card.pack(fill="x", pady=(0, 10))
        row = tk.Frame(card, bg=self._CARD)
        row.pack(fill="x")
        self._lbl(row, "Pasta com os arquivos", 11, True, "#F8FAFC").pack(side="left", padx=(0, 12))
        entry = self._entry(row, self.var_folder)
        entry.pack(side="left", fill="x", expand=True, ipady=6)
        tk.Button(
            row,
            text="Procurar…",
            font=(self._FONT, 10, "bold"),
            fg="#FFFFFF",
            bg="#2563EB",
            activebackground="#1D4ED8",
            activeforeground="#FFFFFF",
            bd=0,
            padx=16,
            pady=7,
            cursor="hand2",
            command=self._browse_folder,
        ).pack(side="left", padx=(8, 0))
        return entry

    def _build_lot_card(self, grid_frame: tk.Misc) -> None:
        lot_card = self._card(grid_frame)
        lot_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        lot_card.columnconfigure(1, weight=1)

        self._lbl(lot_card, "Verificação e identificação", 11, True, "#F8FAFC").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 10)
        )

        def row(index: int, label: str) -> tk.Frame:
            self._lbl(lot_card, label).grid(row=index, column=0, sticky="w", pady=(0, 8), padx=(0, 12))
            box = tk.Frame(lot_card, bg=self._CARD)
            box.grid(row=index, column=1, sticky="w", pady=(0, 8))
            return box

        mode_box = row(1, "Modo")
        mode_group = self._segment_group(mode_box)
        mode_group.pack(anchor="w")
        for text, value in (("Sequencial", "sequential"), ("Automático", "automatic")):
            self._segment(mode_group, text, self.var_verif_mode, value, self._update_verification_mode_state).pack(
                side="left", padx=(0, 1)
            )
        self._lbl(
            mode_box,
            "Sequencial confere ordem e falhas. Automático aceita qualquer ordem e só conta os arquivos.",
            9,
            fg="#94A3B8",
            wraplength=330,
            justify="left",
        ).pack(anchor="w", pady=(4, 0))

        range_box = row(2, "Amostras")
        self._entry_start = self._entry(range_box, self.var_start, 10, "#4ADE80", True)
        self._entry_start.pack(side="left", ipady=4)
        self._lbl(range_box, "até", 10, fg="#94A3B8").pack(side="left", padx=8)
        self._entry_end = self._entry(range_box, self.var_end, 10)
        self._entry_end.pack(side="left", ipady=4)
        self._lbl(range_box, "(final opcional)", 9, fg="#94A3B8").pack(side="left", padx=(8, 0))

        dir_box = row(3, "Direção")
        dir_group = self._segment_group(dir_box)
        dir_group.pack(anchor="w")
        self._radio_step_up = self._segment(dir_group, "Crescente +1", self.var_step, 1)
        self._radio_step_up.pack(side="left", padx=(0, 1))
        self._radio_step_down = self._segment(dir_group, "Decrescente −1", self.var_step, -1)
        self._radio_step_down.pack(side="left")

        name_box = row(4, "Leitura do nome")
        self._combo_ext = ttk.Combobox(
            name_box,
            state="readonly",
            width=26,
            style="Dark.TCombobox",
            font=(self._FONT, 10),
            values=[label for _mode, label in self._EXTRACTION_CHOICES],
        )
        modes = [mode for mode, _label in self._EXTRACTION_CHOICES]
        current = self.var_extraction_mode.get()
        self._combo_ext.current(modes.index(current) if current in modes else 0)
        self._combo_ext.bind("<<ComboboxSelected>>", self._on_ext_combo_change)
        self._combo_ext.pack(anchor="w")

    def _build_sensor_card(self, grid_frame: tk.Misc) -> None:
        sensor_card = self._card(grid_frame)
        sensor_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        sensor_card.columnconfigure(1, weight=1)

        self._lbl(sensor_card, "Regras do sensor e arquivos extras", 11, True, "#F8FAFC").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 10)
        )

        self._lbl(sensor_card, "Modelo do sensor").grid(row=1, column=0, sticky="w")
        files_row = tk.Frame(sensor_card, bg=self._CARD)
        files_row.grid(row=1, column=1, sticky="w", padx=(8, 0))
        files_group = self._segment_group(files_row)
        files_group.pack(anchor="w")
        for val, text in (("inno", "Inno (7)"), ("texas", "Texas (6)"), ("custom", "Outro")):
            self._segment(files_group, text, self.var_files_mode, val, self._update_custom_bounds_state).pack(
                side="left", padx=(0, 1)
            )

        self._custom_bounds_frame = tk.Frame(files_row, bg=self._CARD)
        self._custom_bounds_frame.pack(anchor="w", pady=(8, 0))
        self._lbl(self._custom_bounds_frame, "Arquivos por amostra: de", 9, fg="#94A3B8").pack(side="left", padx=(0, 6))
        self._spin_min = self._spin(self._custom_bounds_frame, self.var_custom_min, 1, 30, 4)
        self._spin_min.pack(side="left")
        self._lbl(self._custom_bounds_frame, "a", 9, fg="#94A3B8").pack(side="left", padx=4)
        self._spin_max = self._spin(self._custom_bounds_frame, self.var_custom_max, 1, 30, 4)
        self._spin_max.pack(side="left")

        opts_box = tk.Frame(sensor_card, bg=self._CARD)
        opts_box.grid(row=3, column=0, columnspan=2, sticky="w", pady=(12, 0))
        for var, label in (
            (self.var_filter_start, "Ignorar amostras anteriores ao início do lote"),
            (self.var_only_new, "Contar apenas arquivos novos após ligar ou Reset"),
            (self.var_warn_unrec, "Alertar arquivos não identificados na pasta"),
            (self.var_sound, "Emitir som ao detectar erro"),
        ):
            tk.Checkbutton(
                opts_box,
                text=label,
                variable=var,
                bg=self._CARD,
                fg="#E2E8F0",
                selectcolor="#0F172A",
                activebackground=self._CARD,
                activeforeground="#FFFFFF",
                font=(self._FONT, 10),
                cursor="hand2",
            ).pack(anchor="w", pady=1)

    def _spin(self, parent: tk.Misc, var: tk.Variable, low: int, high: int, width: int, **kw: object) -> tk.Spinbox:
        return tk.Spinbox(
            parent,
            from_=low,
            to=high,
            width=width,
            textvariable=var,
            font=(self._FONT, 11, "bold"),
            bg="#0F172A",
            fg="#F8FAFC",
            disabledbackground="#1E293B",
            disabledforeground="#64748B",
            buttonbackground="#334155",
            insertbackground="#F8FAFC",
            relief="flat",
            highlightbackground="#334155",
            highlightcolor="#2563EB",
            highlightthickness=1,
            **kw,  # type: ignore[arg-type]
        )

    def _build_blank_config_card(self, wrap: tk.Misc) -> None:
        card = self._card(wrap)
        card.pack(fill="x", pady=(10, 0))

        row = tk.Frame(card, bg=self._CARD)
        row.pack(anchor="w")
        ball = tk.Canvas(row, width=20, height=20, bg=self._CARD, highlightthickness=0, bd=0)
        ball.pack(side="left", padx=(0, 8))
        ball.create_oval(2, 2, 18, 18, fill="#FFFFFF", outline="#CBD5E1", width=1.5)
        self._lbl(row, "Branco", 11, True, "#F8FAFC").pack(side="left", padx=(0, 16))
        self._spin_blank_interval = self._spin(
            row, self.var_blank_interval, 0, 500, 5, command=self._on_blank_interval_changed
        )
        self._spin_blank_interval.pack(side="left", ipady=3)
        self._spin_blank_interval.bind("<KeyRelease>", self._on_blank_interval_changed)
        self._spin_blank_interval.bind("<FocusOut>", self._on_blank_interval_changed)
        self._lbl(row, "amostras entre cada Branco (0 desativa o alerta)", 10, fg="#CBD5E1").pack(
            side="left", padx=(10, 0)
        )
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

        tk.Label(card, text=title, font=("Segoe UI", 9, "bold"), fg="#94A3B8", bg="#111827", anchor="w").pack(fill="x")
        lbl = tk.Label(card, text=initial, font=("Segoe UI", 20, "bold"), fg=value_color, bg="#111827", anchor="w")
        lbl.pack(fill="x")
        return lbl

    def _clean_folder_str(self) -> str:
        return self.var_folder.get().strip().strip('"').strip("'")

    def _on_ext_combo_change(self, _event: tk.Event) -> None:
        index = self._combo_ext.current()
        if 0 <= index < len(self._EXTRACTION_CHOICES):
            self.var_extraction_mode.set(self._EXTRACTION_CHOICES[index][0])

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
        self._sync_blank_baseline_folder()
        self._settings.blank_baseline_completed = self._blank_baseline_completed
        self._settings.blank_baseline_folder = self._blank_baseline_folder
        return self._settings

    def _sync_blank_baseline_folder(self) -> None:
        """Zera a base do Branco quando a pasta muda e passa a associá-la à pasta atual."""
        folder = self._clean_folder_str()
        self._blank_baseline_completed = resolve_blank_baseline(
            self._blank_baseline_completed, self._blank_baseline_folder, folder
        )
        self._blank_baseline_folder = folder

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
        if self._last_result is not None:
            # Sem análise ainda, a contagem é 0 e ajustar a base a apagaria a base restaurada.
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
            self._floating.set_blank_state(interval, since_blank, remaining)

    def _update_panel_blank_card(self, interval: int, since_blank: int, remaining: int) -> None:
        if interval <= 0:
            self._lbl_panel_blank_status.configure(text="Desativado", fg="#64748B")
            self._btn_panel_blank.configure(state="disabled", bg="#1E293B", fg="#64748B")
            return
        if remaining <= 0:
            self._lbl_panel_blank_status.configure(
                text=f"Fazer o Branco · {since_blank} de {interval}",
                fg="#FBBF24",
            )
            self._btn_panel_blank.configure(state="normal", bg="#FDE047", fg="#78350F")
        else:
            self._lbl_panel_blank_status.configure(
                text=f"Faltam {remaining} · {since_blank} de {interval}",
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
                on_config = self._notebook.select() == str(self._tab_config)
                (self._entry_folder if on_config else self._entry_folder_monitor).focus_set()
                self._set_footer("Selecione uma pasta válida antes de ligar o monitoramento.", is_error=True)
                return

            try:
                self._build_analysis_config()
            except ValueError as exc:
                self._toggle.set_state(False, notify=False)
                self._notebook.select(self._tab_config)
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
            self._notebook.select(self._tab_monitor)
            self._restart_watcher()
            self._run_analysis_and_update()
            self._set_footer(f"Monitoramento automático ativo em: {folder_path}", is_error=False)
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
        """Caixa flutuante: exclui (Lixeira) os arquivos da última amostra com quantidade errada."""
        if self._last_result is None or not self._last_result.problem_samples:
            return
        if self._last_result.extra_flagged_files:
            self._set_footer(
                "Exclua primeiro o(s) arquivo(s) combine; depois use Repetir.",
                is_error=True,
            )
            return
        self._repeat_samples([self._last_result.problem_samples[-1]], confirm_override)

    def _repeat_from_panel(self, confirm_override: bool | None = None) -> None:
        """Painel: Repetir em todas as amostras com erro ou só na selecionada (escopo Individual)."""
        if self._last_result is None:
            return
        if self._last_result.extra_flagged_files:
            self._set_footer(
                "Exclua primeiro o(s) arquivo(s) combine; depois use Repetir.",
                is_error=True,
            )
            return
        targets = self._repeat_targets()
        if not targets:
            return
        self._repeat_samples(targets, confirm_override)

    def _repeat_samples(self, targets: list[SampleRecord], confirm_override: bool | None = None) -> None:
        """Confirma (Sim/Não), envia os arquivos das amostras para a Lixeira e relê a pasta."""
        if self._last_result is None or not targets:
            return
        if confirm_override is None:
            if len(targets) == 1:
                dialog: ConfirmRepeatDialog | ConfirmRepeatManyDialog = ConfirmRepeatDialog(
                    self,
                    sample_id=targets[0].display_id,
                    file_count=targets[0].file_count,
                    expected_label=self._last_result.expected_label,
                )
            else:
                dialog = ConfirmRepeatManyDialog(
                    self,
                    tuple((t.display_id, t.file_count) for t in targets),
                    self._last_result.expected_label,
                )
            confirmed = dialog.confirmed
        else:
            confirmed = confirm_override

        if not confirmed:
            return

        folder = Path(self._clean_folder_str())
        removed = 0
        removed_names: set[str] = set()
        for target in targets:
            for filename in target.files:
                if _move_to_recycle_bin(folder / filename):
                    removed += 1
                    removed_names.add(filename)

        if removed_names:
            self._corrected_files = frozenset(
                f for f in self._corrected_files if f not in removed_names
            )
        target_ids = [t.display_id for t in targets]
        self._floating_muted_alerts = {
            key
            for key in self._floating_muted_alerts
            if not any(sample_id in key[1] for sample_id in target_ids)
        }
        self._run_analysis_and_update(check_batch_end=self._last_check_batch_end)
        if len(targets) == 1:
            message = f"Amostra {targets[0].display_id} ({removed} arquivo(s)) removida para refazer a leitura."
        else:
            message = (
                f"{len(targets)} amostras ({', '.join(target_ids)}) — {removed} arquivo(s) "
                "removidos para refazer a leitura."
            )
        self._set_footer(message, is_error=False)

    # --- Escopo dos alertas (Todos / Individual) e botões do Painel ---------------------------
    @staticmethod
    def _alert_key(alert: object) -> tuple[str, str]:
        return (alert.kind, alert.detail)  # type: ignore[attr-defined]

    def _selected_alert_index(self) -> int | None:
        keys = [self._alert_key(a) for a in self._panel_alerts]
        if not keys:
            return None
        if self._selected_alert_key in keys:
            return keys.index(self._selected_alert_key)
        return 0

    def _select_alert(self, index: int) -> None:
        if not 0 <= index < len(self._panel_alerts):
            return
        self._selected_alert_key = self._alert_key(self._panel_alerts[index])
        if self.var_alert_scope.get() != "one":
            self.var_alert_scope.set("one")
        self._on_alert_scope_changed()

    def _on_alert_scope_changed(self) -> None:
        individual = self.var_alert_scope.get() == "one"
        if individual:
            idx = self._selected_alert_index()
            self._selected_alert_key = None if idx is None else self._alert_key(self._panel_alerts[idx])
        self._alerts_text.configure(cursor="hand2" if individual and self._panel_alerts else "arrow")
        self._apply_alert_selection()
        self._update_panel_action_buttons()

    def _apply_alert_selection(self) -> None:
        text = self._alerts_text
        text.tag_remove("alert_sel", "1.0", "end")
        if not self._panel_alerts:
            return
        if self.var_alert_scope.get() == "one":
            idx = self._selected_alert_index()
            indices = [] if idx is None else [idx]
        else:
            indices = list(range(len(self._panel_alerts)))
        for i in indices:
            span = text.tag_ranges(f"alert_{i}")
            if span:
                text.tag_add("alert_sel", span[0], span[1])

    def _repeat_targets(self) -> list[SampleRecord]:
        result = self._panel_result
        if result is None:
            return []
        problems = list(result.problem_samples)
        if self.var_alert_scope.get() != "one":
            return problems
        idx = self._selected_alert_index()
        if idx is None:
            return []
        sample_id = self._panel_alerts[idx].sample_id
        return [rec for rec in problems if sample_id and rec.display_id == sample_id]

    def _update_panel_action_buttons(self) -> None:
        result = self._panel_result
        extra = len(result.extra_flagged_files) if result is not None else 0
        repeat_enabled = bool(self._repeat_targets()) and extra == 0
        self._btn_panel_repeat.configure(
            state="normal" if repeat_enabled else "disabled",
            bg="#16A34A" if repeat_enabled else "#1E293B",
        )
        ignore_enabled = bool(self._panel_alerts)
        self._btn_panel_fix.configure(
            state="normal" if ignore_enabled else "disabled",
            bg="#DC2626" if ignore_enabled else "#1E293B",
        )

    def _ignore_from_panel(self) -> None:
        """Ignorar: todos os alertas (releitura) ou só o selecionado (escopo Individual)."""
        if self.var_alert_scope.get() != "one":
            self._correct_sequence_from_folder()
            return
        idx = self._selected_alert_index()
        if idx is None or self._last_result is None:
            return
        alert = self._panel_alerts[idx]
        self._floating_muted_alerts.add(self._alert_key(alert))
        try:
            cfg: AnalysisConfig | None = self._build_analysis_config(check_batch_end=self._last_check_batch_end)
        except ValueError:
            cfg = None
        self._render_result(self._last_result, cfg)
        self._set_footer(
            f"Ignorado na caixa flutuante: {alert.title}"
            f"{' (' + alert.sample_id + ')' if alert.sample_id else ''}. O alerta continua no Painel.",
            is_error=False,
        )

    # --- Tabela ---------------------------------------------------------------------------
    _STATUS_LABELS = {
        "ok": "OK",
        "in_progress": "Em andamento",
        "incomplete": "Incompleta",
        "repeated": "Repetida",
        "out_of_order": "Fora de ordem",
    }

    def _render_table(self, result: AnalysisResult) -> None:
        """Mostra mais recentes no topo; o filtro pode limitar a amostras com erro."""
        for row_id in self._tree.get_children():
            self._tree.delete(row_id)
        errors_only = self.var_table_filter.get() == "errors"
        shown = 0
        for rec in reversed(result.samples):
            tag = "ok"
            if rec.status == "in_progress":
                tag = "in_progress"
            elif rec.status in ("incomplete", "repeated", "out_of_order"):
                tag = "error"
            if errors_only and tag != "error":
                continue
            self._tree.insert(
                "",
                "end",
                values=(
                    rec.display_id,
                    f"{rec.file_count}/{result.expected_label}",
                    self._STATUS_LABELS.get(rec.status, rec.status),
                    rec.note,
                ),
                tags=(tag,),
            )
            shown += 1
        if errors_only and shown == 0:
            self._tree.insert("", "end", values=("—", "", "Nenhum erro", ""), tags=("ok",))

    def _on_table_filter_changed(self) -> None:
        if self._last_result is not None:
            self._render_table(self._last_result)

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
        self._panel_alerts = panel_alerts
        self._panel_result = result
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

        self._btn_panel_del_combine.configure(
            state="normal" if total_extra_count > 0 else "disabled",
            bg="#D97706" if total_extra_count > 0 else "#1E293B",
            text=f"Excluir combine ({total_extra_count})" if total_extra_count > 0 else "Excluir combine",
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
            for idx, alert in enumerate(panel_alerts):
                block_start = self._alerts_text.index("end-1c")
                self._alerts_text.insert("end", f"{idx + 1}. {alert.title}\n", "err_title")
                self._alerts_text.insert("end", f"   {alert.detail}\n\n", "err_body")
                tag = f"alert_{idx}"
                self._alerts_text.tag_add(tag, block_start, self._alerts_text.index("end-1c"))
                self._alerts_text.tag_bind(tag, "<Button-1>", lambda _e, i=idx: self._select_alert(i))
            if muted_count > 0:
                self._alerts_text.insert(
                    "end",
                    "(Erro mantido no Painel; caixa flutuante liberada em verde após Ignorar)\n",
                    "muted",
                )
        self._alerts_text.configure(state="disabled")
        self._on_alert_scope_changed()

        self._render_table(result)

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

        # Laranja = analisando (amostra atual ainda recebendo arquivos); vale também com erros já ignorados
        floating_pending = (not floating_has_error) and (pending_sample is not None)

        is_auto_mode = cfg is not None and cfg.sequence_mode == "automatic"
        ok_prefix = "Automático" if is_auto_mode else "Em sequência"

        # "Ignorar" (silencia o erro na caixa e o deixa no Painel) vale para qualquer erro,
        # exceto enquanto houver combine a excluir.
        show_fix_button = floating_has_error and floating_extra_count == 0

        if self._floating is not None and self._floating.winfo_exists():
            done_text = f"{completed_count} concluída{'' if completed_count == 1 else 's'}"
            if floating_has_error:
                if floating_extra_count > 0:
                    noun = "arquivo" if floating_extra_count == 1 else "arquivos"
                    status_text = f"Erro: {floating_extra_count} {noun} combine na pasta"
                else:
                    status_text = f"Erro: {floating_alerts[0].title}"
            elif floating_pending and pending_sample is not None:
                # Contando os arquivos da amostra atual: laranja, mesmo com erros já ignorados no Painel
                status_text = (
                    f"Lendo {pending_sample.display_id} "
                    f"({pending_sample.file_count}/{result.expected_label}) · "
                    + (f"erro no painel ({muted_count})" if muted_count > 0 else "aguardando")
                )
            elif muted_count > 0:
                status_text = f"Erro no painel ({muted_count}) · {done_text}"
            elif self._just_corrected:
                status_text = f"Corrigido · {done_text} ({total_folder_files} arquivos)"
            elif batch_complete:
                status_text = f"Lote completo · {done_text}"
            elif result.total_samples == 0:
                status_text = f"{ok_prefix} · aguardando arquivos"
            else:
                status_text = f"{ok_prefix} · {done_text}"

            # Histórico: amostras já passadas, da mais recente para a mais antiga
            floating_history = tuple(
                rec.display_id for rec in sorted(result.samples, key=lambda r: r.index, reverse=True) if not rec.is_current
            )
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
                is_pending=floating_pending,
                blank_interval=blank_interval,
                blank_since=blank_since,
                blank_remaining=blank_remaining,
                force_shake=new_error_occurred,
                history=floating_history,
                completed_count=completed_count,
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
        self._panel_alerts = []
        self._panel_result = None
        self._selected_alert_key = None
        self._btn_panel_del_combine.configure(state="disabled", bg="#1E293B", text="Excluir combine")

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
