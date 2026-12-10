"""Caixa flutuante horizontal, movível na tela, com status legível, alerta visual e ações rápidas."""

from __future__ import annotations

import tkinter as tk
from typing import Callable

_FONT = "Segoe UI"
_BAR_WIDTH = 120
_BAR_HEIGHT = 6

_THEMES = {
    "ok": {
        "border": "#22C55E",
        "bg": "#0F172A",
        "title_fg": "#94A3B8",
        "curr_fg": "#4ADE80",
        "status_fg": "#E2E8F0",
        "meta_fg": "#94A3B8",
        "badge_bg": "#065F46",
        "badge_fg": "#D1FAE5",
        "divider": "#334155",
        "btn_bg": "#1E293B",
    },
    "pending": {
        "border": "#F59E0B",
        "bg": "#1F1606",
        "title_fg": "#FDE68A",
        "curr_fg": "#FBBF24",
        "status_fg": "#FDE68A",
        "meta_fg": "#E7C97A",
        "badge_bg": "#B45309",
        "badge_fg": "#FEF3C7",
        "divider": "#78350F",
        "btn_bg": "#451A03",
    },
    "error": {
        "border": "#EF4444",
        "bg": "#450A0A",
        "title_fg": "#FECACA",
        "curr_fg": "#FFFFFF",
        "status_fg": "#FFFFFF",
        "meta_fg": "#FECACA",
        "badge_bg": "#991B1B",
        "badge_fg": "#FFFFFF",
        "divider": "#7F1D1D",
        "btn_bg": "#7F1D1D",
    },
}


class FloatingMonitorWidget(tk.Toplevel):
    """Caixa flutuante horizontal sempre visível durante o monitoramento."""

    WIDTH = 660
    HEIGHT = 120

    _SHAKE_OFFSETS = (
        (9, 0),
        (-9, 2),
        (8, -2),
        (-8, 1),
        (6, -1),
        (-6, 0),
        (4, 1),
        (-4, 0),
        (2, 0),
        (0, 0),
    )

    def __init__(
        self,
        master: tk.Misc,
        on_open_main: Callable[[], None],
        on_position_changed: Callable[[int, int], None],
        on_correct_sequence: Callable[[], None] | None = None,
        on_delete_combine: Callable[[], None] | None = None,
        on_repeat_sample: Callable[[], None] | None = None,
        on_confirm_blank: Callable[[], None] | None = None,
        on_reset_blank_ok: Callable[[], None] | None = None,
        initial_x: int | None = None,
        initial_y: int | None = None,
    ) -> None:
        super().__init__(master)
        self._on_open_main = on_open_main
        self._on_position_changed = on_position_changed
        self._on_correct_sequence = on_correct_sequence
        self._on_delete_combine = on_delete_combine
        self._on_repeat_sample = on_repeat_sample
        self._on_confirm_blank = on_confirm_blank
        self._on_reset_blank_ok = on_reset_blank_ok

        self.overrideredirect(True)
        self.attributes("-topmost", True)

        screen_w = self.winfo_screenwidth()
        x = initial_x if initial_x is not None else max(20, screen_w - self.WIDTH - 28)
        y = initial_y if initial_y is not None else 28
        x = max(0, min(x, max(0, screen_w - self.WIDTH)))
        y = max(0, min(y, max(0, self.winfo_screenheight() - self.HEIGHT)))
        self._base_x = x
        self._base_y = y
        self.geometry(f"{self.WIDTH}x{self.HEIGHT}+{x}+{y}")

        self._dragging = False
        self._drag_offset_x = 0
        self._drag_offset_y = 0
        self._has_error = False
        self._shake_after_id: str | None = None
        self._repeat_shake_after_id: str | None = None
        self._shake_step = 0
        self._blank_interval = 15
        self._blank_since = 0
        self._blank_remaining = 15
        self._blank_pulsing = False
        self._blank_pulse_phase = False
        self._blank_pulse_after_id: str | None = None
        self._theme = _THEMES["ok"]

        self._build_ui()
        self._apply_theme(is_error=False)
        self._bind_drag(self)

    def _label(self, parent: tk.Misc, size: int, weight: str = "bold", **kw: object) -> tk.Label:
        return tk.Label(parent, font=(_FONT, size, weight), anchor="w", bd=0, **kw)  # type: ignore[arg-type]

    def _action_button(self, text: str, bg: str, active: str, command: Callable[[], None]) -> tk.Button:
        return tk.Button(
            self._actions_row,
            text=text,
            font=(_FONT, 10, "bold"),
            fg="#FFFFFF",
            bg=bg,
            activebackground=active,
            activeforeground="#FFFFFF",
            bd=0,
            padx=12,
            pady=3,
            cursor="hand2",
            command=command,
        )

    def _build_ui(self) -> None:
        self._outer = tk.Frame(self, bd=0, highlightthickness=0)
        self._outer.pack(fill="both", expand=True)
        self._inner = tk.Frame(self._outer, bd=0)
        self._inner.pack(fill="both", expand=True, padx=2, pady=2)
        self._body = tk.Frame(self._inner)
        self._body.pack(fill="both", expand=True, padx=12, pady=8)
        self._top_row = self._body

        # Botão compacto para abrir/focar o painel principal (à direita)
        self._btn_open = tk.Button(
            self._body,
            text="Painel",
            font=(_FONT, 9, "bold"),
            fg="#E2E8F0",
            activeforeground="#FFFFFF",
            bd=0,
            padx=10,
            pady=3,
            cursor="hand2",
            command=self._on_open_main,
        )
        self._btn_open.pack(side="right", anchor="n", padx=(8, 0))

        # Coluna 1: amostra atual (o dado principal)
        self._curr_col = tk.Frame(self._body, width=150)
        self._curr_col.pack(side="left", fill="y")
        self._curr_col.pack_propagate(False)
        self._curr_header = tk.Frame(self._curr_col)
        self._curr_header.pack(fill="x")
        self._lbl_curr_title = self._label(self._curr_header, 9, text="Amostra atual")
        self._lbl_curr_title.pack(side="left")
        self._lbl_count_badge = tk.Label(self._curr_header, text="0/7", font=(_FONT, 9, "bold"), padx=6, bd=0)
        self._lbl_count_badge.pack(side="right")
        self._lbl_curr_val = self._label(self._curr_col, 30, text="-")
        self._lbl_curr_val.pack(fill="x")

        self._divider = tk.Frame(self._body, width=1)
        self._divider.pack(side="left", fill="y", padx=6, pady=2)

        # Coluna 2: status em frase, informação secundária e ações do erro
        self._status_col = tk.Frame(self._body, width=210)
        self._status_col.pack(side="left", fill="both", expand=True)
        self._status_col.pack_propagate(False)
        self._lbl_status = tk.Label(
            self._status_col,
            text="",
            font=(_FONT, 11, "bold"),
            anchor="w",
            justify="left",
            wraplength=200,
            bd=0,
        )
        self._lbl_status.pack(fill="x")
        self._lbl_meta = self._label(self._status_col, 9, "normal", text="", wraplength=200, justify="left")
        self._lbl_meta.pack(fill="x", pady=(2, 0))
        self._actions_row = tk.Frame(self._status_col)
        self._btn_del_combine = self._action_button(
            "Excluir combine", "#D97706", "#B45309", self._handle_delete_combine
        )
        self._btn_repeat = self._action_button("Repetir", "#DC2626", "#B91C1C", self._handle_repeat_sample)
        self._btn_fix = self._action_button("Corrigir", "#16A34A", "#15803D", self._handle_correct_sequence)

        # Coluna 3: Branco (título, contagem, barra de progresso ou OK no limite)
        self._divider3 = tk.Frame(self._body, width=1)
        self._divider3.pack(side="left", fill="y", padx=6, pady=2)
        self._btn_blank = tk.Frame(
            self._body, width=172, highlightbackground="#64748B", highlightthickness=1, cursor="hand2", padx=8, pady=4
        )
        self._btn_blank.pack(side="left", fill="y", pady=1)
        self._btn_blank.pack_propagate(False)

        self._blank_top_row = tk.Frame(self._btn_blank, cursor="hand2")
        self._blank_top_row.pack(fill="x")
        self._blank_ball_canvas = tk.Canvas(
            self._blank_top_row, width=14, height=14, highlightthickness=0, bd=0, cursor="hand2"
        )
        self._blank_ball_canvas.pack(side="left", padx=(0, 5))
        self._blank_ball_id = self._blank_ball_canvas.create_oval(
            2, 2, 12, 12, fill="#FFFFFF", outline="#CBD5E1", width=1
        )
        self._lbl_blank_title = self._label(self._blank_top_row, 9, text="Branco", cursor="hand2")
        self._lbl_blank_title.pack(side="left", fill="x", expand=True)

        self._blank_vals_row = tk.Frame(self._btn_blank, cursor="hand2")
        self._blank_vals_row.pack(fill="x", pady=(4, 0))
        self._lbl_blank_sub = self._label(self._blank_vals_row, 9, text="0 de 15", cursor="hand2")
        self._lbl_blank_sub.pack(side="left")
        self._btn_blank_ok = tk.Button(
            self._blank_vals_row,
            text="OK",
            font=(_FONT, 13, "bold"),
            fg="#FFFFFF",
            bg="#16A34A",
            activebackground="#15803D",
            activeforeground="#FFFFFF",
            bd=0,
            padx=16,
            pady=3,
            cursor="hand2",
            command=self._handle_blank_ok_click,
        )

        self._blank_bar = tk.Canvas(
            self._btn_blank, width=_BAR_WIDTH, height=_BAR_HEIGHT, highlightthickness=0, bd=0, cursor="hand2"
        )
        self._blank_bar.pack(anchor="w", pady=(6, 0))
        self._blank_bar_fill = self._blank_bar.create_rectangle(0, 0, 0, _BAR_HEIGHT, fill="#F8FAFC", width=0)

        for blank_w in (
            self._btn_blank,
            self._blank_top_row,
            self._blank_ball_canvas,
            self._lbl_blank_title,
            self._blank_vals_row,
            self._lbl_blank_sub,
            self._blank_bar,
        ):
            blank_w.bind("<Button-1>", self._handle_blank_click)

    def _handle_delete_combine(self) -> None:
        if self._on_delete_combine is not None:
            self._on_delete_combine()

    def _handle_correct_sequence(self) -> None:
        if self._on_correct_sequence is not None:
            self._on_correct_sequence()

    def _handle_repeat_sample(self) -> None:
        if self._on_repeat_sample is not None:
            self._on_repeat_sample()

    def _handle_blank_click(self, _event: tk.Event | None = None) -> None:
        if self._on_confirm_blank is not None:
            self._on_confirm_blank()

    def _handle_blank_ok_click(self) -> None:
        if self._on_reset_blank_ok is not None:
            self._on_reset_blank_ok()
        elif self._on_confirm_blank is not None:
            self._on_confirm_blank()

    def _bind_drag(self, widget: tk.Misc) -> None:
        if widget in (
            self._btn_open,
            self._btn_fix,
            self._btn_del_combine,
            self._btn_repeat,
            self._btn_blank,
            self._btn_blank_ok,
        ):
            return
        widget.bind("<ButtonPress-1>", self._start_drag, add="+")
        widget.bind("<B1-Motion>", self._on_drag, add="+")
        widget.bind("<ButtonRelease-1>", self._end_drag, add="+")
        widget.configure(cursor="fleur")
        for child in widget.winfo_children():
            self._bind_drag(child)

    def _start_drag(self, event: tk.Event) -> None:
        self._dragging = True
        self._stop_shake()
        self._drag_offset_x = event.x_root - self.winfo_x()
        self._drag_offset_y = event.y_root - self.winfo_y()

    def _on_drag(self, event: tk.Event) -> None:
        if not self._dragging:
            return
        new_x = event.x_root - self._drag_offset_x
        new_y = event.y_root - self._drag_offset_y
        self._base_x = new_x
        self._base_y = new_y
        self.geometry(f"+{new_x}+{new_y}")

    def _end_drag(self, _event: tk.Event) -> None:
        self._dragging = False
        self._base_x = self.winfo_x()
        self._base_y = self.winfo_y()
        self._on_position_changed(self._base_x, self._base_y)

    def _apply_theme(self, is_error: bool, is_pending: bool = False) -> None:
        theme = _THEMES["error" if is_error else ("pending" if is_pending else "ok")]
        self._theme = theme
        bg = theme["bg"]

        self._outer.configure(bg=theme["border"])
        for frame in (
            self._inner,
            self._body,
            self._curr_col,
            self._curr_header,
            self._status_col,
            self._actions_row,
        ):
            frame.configure(bg=bg)
        self._divider.configure(bg=theme["divider"])
        self._divider3.configure(bg=theme["divider"])
        self._lbl_curr_title.configure(bg=bg, fg=theme["title_fg"])
        self._lbl_curr_val.configure(bg=bg, fg=theme["curr_fg"])
        self._lbl_count_badge.configure(bg=theme["badge_bg"], fg=theme["badge_fg"])
        self._lbl_status.configure(bg=bg, fg=theme["status_fg"])
        self._lbl_meta.configure(bg=bg, fg=theme["meta_fg"])
        self._btn_open.configure(bg=theme["btn_bg"], activebackground=theme["divider"])

    def update_state(
        self,
        current_sample: str,
        previous_sample: str,
        file_count: int,
        expected_label: str,
        total_folder_files: int,
        has_error: bool,
        extra_count: int,
        status_text: str,
        has_repeat_problem: bool = False,
        show_fix_button: bool | None = None,
        is_pending: bool = False,
        blank_interval: int = 15,
        blank_since: int = 0,
        blank_remaining: int = 15,
        force_shake: bool = False,
    ) -> None:
        """Atualiza amostra, status, ações do erro, Branco e tremor."""
        self._lbl_curr_val.configure(text=current_sample or "-")
        self._lbl_count_badge.configure(text=f"{file_count}/{expected_label}")
        self._lbl_status.configure(text=status_text)
        noun = "arquivo" if total_folder_files == 1 else "arquivos"
        self._lbl_meta.configure(text=f"Anterior {previous_sample or '-'} · {total_folder_files} {noun} na pasta")

        self.set_blank_state(blank_interval, blank_since, blank_remaining)

        # Fluxo em etapas: 1º Excluir combine; só depois mostra Repetir / Corrigir
        fix_visible = has_error if show_fix_button is None else bool(show_fix_button)
        if extra_count > 0:
            self._btn_del_combine.configure(text=f"Excluir combine ({extra_count})")
            wanted = [self._btn_del_combine]
        else:
            wanted = [b for b, show in ((self._btn_repeat, has_repeat_problem), (self._btn_fix, fix_visible)) if show]
        self._show_actions(wanted)

        became_error = has_error and not self._has_error
        self._has_error = has_error
        self._apply_theme(is_error=has_error, is_pending=(is_pending and not has_error))

        if has_error:
            if became_error or force_shake:
                self.trigger_shake()
            self._schedule_repeat_shake()
        else:
            self._cancel_repeat_shake()
            self._stop_shake()

    def _show_actions(self, wanted: list[tk.Button]) -> None:
        for button in (self._btn_del_combine, self._btn_repeat, self._btn_fix):
            if button not in wanted and button.winfo_ismapped():
                button.pack_forget()
        for button in wanted:
            if not button.winfo_ismapped():
                button.pack(side="left", padx=(0, 6))
        if wanted:
            self._lbl_meta.pack_forget()
            if not self._actions_row.winfo_ismapped():
                self._actions_row.pack(fill="x", pady=(4, 0))
        else:
            if self._actions_row.winfo_ismapped():
                self._actions_row.pack_forget()
            if not self._lbl_meta.winfo_ismapped():
                self._lbl_meta.pack(fill="x", pady=(2, 0))

    def set_blank_state(self, interval: int, since: int, remaining: int) -> None:
        """Atualiza a contagem do Branco e redesenha o bloco (OK aparece no limite)."""
        self._blank_interval = max(0, int(interval))
        self._blank_since = max(0, int(since))
        self._blank_remaining = max(0, int(remaining))
        self._update_blank_display()

    def trigger_shake(self) -> None:
        if self._dragging:
            return
        self._stop_shake()
        self._shake_step = 0
        self._run_shake_step()

    def _run_shake_step(self) -> None:
        if self._dragging or not self.winfo_exists():
            return
        if self._shake_step >= len(self._SHAKE_OFFSETS):
            self.geometry(f"+{self._base_x}+{self._base_y}")
            self._shake_after_id = None
            return
        dx, dy = self._SHAKE_OFFSETS[self._shake_step]
        self.geometry(f"+{self._base_x + dx}+{self._base_y + dy}")
        self._shake_step += 1
        self._shake_after_id = self.after(30, self._run_shake_step)

    def _stop_shake(self) -> None:
        if self._shake_after_id is not None:
            try:
                self.after_cancel(self._shake_after_id)
            except tk.TclError:
                pass
            self._shake_after_id = None
        if self.winfo_exists() and not self._dragging:
            self.geometry(f"+{self._base_x}+{self._base_y}")

    def _schedule_repeat_shake(self) -> None:
        if self._repeat_shake_after_id is not None:
            return
        self._repeat_shake_after_id = self.after(4200, self._on_repeat_shake)

    def _on_repeat_shake(self) -> None:
        self._repeat_shake_after_id = None
        if self._has_error and self.winfo_exists():
            self.trigger_shake()
            self._schedule_repeat_shake()

    def _update_blank_display(self) -> None:
        if self._blank_interval <= 0:
            self._blank_pulsing = False
            self._cancel_blank_pulse()
            if self._btn_blank.winfo_ismapped():
                self._btn_blank.pack_forget()
            if self._divider3.winfo_ismapped():
                self._divider3.pack_forget()
            return

        if not self._divider3.winfo_ismapped():
            self._divider3.pack(side="left", fill="y", padx=6, pady=2)
        if not self._btn_blank.winfo_ismapped():
            self._btn_blank.pack(side="left", fill="y", pady=1)

        ratio = min(self._blank_since, self._blank_interval) / self._blank_interval
        self._blank_bar.coords(self._blank_bar_fill, 0, 0, round(_BAR_WIDTH * ratio), _BAR_HEIGHT)
        self._lbl_blank_sub.configure(text=f"{self._blank_since} de {self._blank_interval}")

        if self._blank_remaining <= 0:
            self._lbl_blank_title.configure(text="Fazer o Branco")
            if self._blank_bar.winfo_ismapped():
                self._blank_bar.pack_forget()
            if not self._btn_blank_ok.winfo_ismapped():
                self._btn_blank_ok.pack(side="right")
            if not self._blank_pulsing:
                self._blank_pulsing = True
                self._blank_pulse_phase = True
                self._apply_blank_theme()
                self._schedule_blank_pulse()
            else:
                self._apply_blank_theme()
        else:
            self._lbl_blank_title.configure(text=f"Branco · faltam {self._blank_remaining}")
            if self._btn_blank_ok.winfo_ismapped():
                self._btn_blank_ok.pack_forget()
            if not self._blank_bar.winfo_ismapped():
                self._blank_bar.pack(anchor="w", pady=(6, 0))
            self._blank_pulsing = False
            self._blank_pulse_phase = False
            self._cancel_blank_pulse()
            self._apply_blank_theme()

    def _apply_blank_theme(self) -> None:
        if self._blank_pulsing and self._blank_pulse_phase:
            bg, border = "#FEF08A", "#FFFFFF"
            title_fg, sub_fg = "#78350F", "#92400E"
            ball_outline, ball_width = "#D97706", 2
        elif self._blank_pulsing:
            bg, border = "#D97706", "#FDE047"
            title_fg, sub_fg = "#FFFFFF", "#FEF3C7"
            ball_outline, ball_width = "#FEF08A", 1.5
        else:
            bg, border = "#1E293B", "#64748B"
            title_fg, sub_fg = "#F8FAFC", "#CBD5E1"
            ball_outline, ball_width = "#CBD5E1", 1

        self._btn_blank.configure(bg=bg, highlightbackground=border)
        self._blank_top_row.configure(bg=bg)
        self._blank_vals_row.configure(bg=bg)
        self._blank_ball_canvas.configure(bg=bg)
        self._blank_ball_canvas.itemconfigure(
            self._blank_ball_id, fill="#FFFFFF", outline=ball_outline, width=ball_width
        )
        self._blank_bar.configure(bg="#0F172A")
        self._lbl_blank_title.configure(bg=bg, fg=title_fg)
        self._lbl_blank_sub.configure(bg=bg, fg=sub_fg)

    def _schedule_blank_pulse(self) -> None:
        if self._blank_pulse_after_id is not None or not self._blank_pulsing:
            return
        self._blank_pulse_after_id = self.after(420, self._on_blank_pulse_tick)

    def _on_blank_pulse_tick(self) -> None:
        self._blank_pulse_after_id = None
        if self._blank_pulsing and self.winfo_exists():
            self._blank_pulse_phase = not self._blank_pulse_phase
            self._apply_blank_theme()
            self._schedule_blank_pulse()

    def _cancel_blank_pulse(self) -> None:
        if self._blank_pulse_after_id is not None:
            try:
                self.after_cancel(self._blank_pulse_after_id)
            except tk.TclError:
                pass
            self._blank_pulse_after_id = None

    def _cancel_repeat_shake(self) -> None:
        if self._repeat_shake_after_id is not None:
            try:
                self.after_cancel(self._repeat_shake_after_id)
            except tk.TclError:
                pass
            self._repeat_shake_after_id = None

    def destroy(self) -> None:
        self._cancel_blank_pulse()
        self._cancel_repeat_shake()
        self._stop_shake()
        super().destroy()
