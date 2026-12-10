"""Widget flutuante retangular horizontal, movível na tela, com alerta visual, tremor e ações rápidas."""

from __future__ import annotations

import tkinter as tk
from typing import Callable


class FloatingMonitorWidget(tk.Toplevel):
    """Caixa flutuante horizontal sempre visível durante o monitoramento."""

    WIDTH = 604
    HEIGHT = 112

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
        try:
            self.attributes("-alpha", 0.96)
        except tk.TclError:
            pass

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

        self._build_ui()
        self._apply_theme(is_error=False)
        self._bind_drag(self)

    def _build_ui(self) -> None:
        self._outer = tk.Frame(self, bg="#22C55E", bd=0, highlightthickness=0)
        self._outer.pack(fill="both", expand=True)

        self._inner = tk.Frame(self._outer, bg="#0F172A", bd=0)
        self._inner.pack(fill="both", expand=True, padx=2, pady=2)

        self._accent = tk.Frame(self._inner, bg="#22C55E", width=8)
        self._accent.pack(side="left", fill="y")

        self._body = tk.Frame(self._inner, bg="#0F172A")
        self._body.pack(side="left", fill="both", expand=True, padx=10, pady=6)

        # Linha superior: Anterior | Atual | Total Arquivos Pasta | Botão Painel
        top_row = tk.Frame(self._body, bg="#0F172A")
        top_row.pack(fill="x", expand=True)
        self._top_row = top_row

        # Bloco ANTERIOR
        prev_col = tk.Frame(top_row, bg="#0F172A", width=86)
        prev_col.pack(side="left", fill="y", padx=(0, 6))
        prev_col.pack_propagate(False)
        self._prev_col = prev_col

        self._lbl_prev_title = tk.Label(
            prev_col,
            text="ANTERIOR",
            font=("Segoe UI", 8, "bold"),
            fg="#94A3B8",
            bg="#0F172A",
            anchor="w",
        )
        self._lbl_prev_title.pack(fill="x")

        self._lbl_prev_val = tk.Label(
            prev_col,
            text="-",
            font=("Segoe UI", 16, "bold"),
            fg="#E2E8F0",
            bg="#0F172A",
            anchor="w",
        )
        self._lbl_prev_val.pack(fill="x")

        # Divisor 1
        self._divider = tk.Frame(top_row, bg="#334155", width=1)
        self._divider.pack(side="left", fill="y", padx=4, pady=2)

        # Bloco ATUAL
        curr_col = tk.Frame(top_row, bg="#0F172A")
        curr_col.pack(side="left", fill="both", expand=True, padx=(6, 4))
        self._curr_col = curr_col

        curr_header = tk.Frame(curr_col, bg="#0F172A")
        curr_header.pack(fill="x")
        self._curr_header = curr_header

        self._lbl_curr_title = tk.Label(
            curr_header,
            text="ATUAL",
            font=("Segoe UI", 8, "bold"),
            fg="#94A3B8",
            bg="#0F172A",
            anchor="w",
        )
        self._lbl_curr_title.pack(side="left")

        self._lbl_count_badge = tk.Label(
            curr_header,
            text="0/7",
            font=("Segoe UI", 8, "bold"),
            fg="#D1FAE5",
            bg="#065F46",
            padx=6,
            pady=0,
        )
        self._lbl_count_badge.pack(side="right")

        self._lbl_curr_val = tk.Label(
            curr_col,
            text="-",
            font=("Segoe UI", 19, "bold"),
            fg="#4ADE80",
            bg="#0F172A",
            anchor="w",
        )
        self._lbl_curr_val.pack(fill="x")

        # Divisor 2
        self._divider2 = tk.Frame(top_row, bg="#334155", width=1)
        self._divider2.pack(side="left", fill="y", padx=4, pady=2)

        # Bloco TOTAL DE ARQUIVOS NA PASTA
        total_col = tk.Frame(top_row, bg="#0F172A", width=86)
        total_col.pack(side="left", fill="y", padx=(4, 4))
        total_col.pack_propagate(False)
        self._total_col = total_col

        self._lbl_total_title = tk.Label(
            total_col,
            text="ARQ. PASTA",
            font=("Segoe UI", 8, "bold"),
            fg="#94A3B8",
            bg="#0F172A",
            anchor="w",
        )
        self._lbl_total_title.pack(fill="x")

        self._lbl_total_val = tk.Label(
            total_col,
            text="0",
            font=("Segoe UI", 16, "bold"),
            fg="#38BDF8",
            bg="#0F172A",
            anchor="w",
        )
        self._lbl_total_val.pack(fill="x")

        # Divisor 3 + Botão interativo BRANCO (contagem regressiva + pulso)
        self._divider3 = tk.Frame(top_row, bg="#334155", width=1)
        self._divider3.pack(side="left", fill="y", padx=4, pady=2)

        self._btn_blank = tk.Frame(
            top_row,
            bg="#1E293B",
            width=136,
            highlightbackground="#64748B",
            highlightthickness=1,
            cursor="hand2",
            padx=8,
            pady=3,
        )
        self._btn_blank.pack(side="left", fill="y", padx=(4, 4), pady=1)
        self._btn_blank.pack_propagate(False)

        self._blank_top_row = tk.Frame(self._btn_blank, bg="#1E293B", cursor="hand2")
        self._blank_top_row.pack(fill="x")

        self._blank_ball_canvas = tk.Canvas(
            self._blank_top_row,
            width=14,
            height=14,
            bg="#1E293B",
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._blank_ball_canvas.pack(side="left", padx=(0, 4))
        self._blank_ball_id = self._blank_ball_canvas.create_oval(
            2, 2, 12, 12, fill="#FFFFFF", outline="#CBD5E1", width=1
        )

        self._lbl_blank_title = tk.Label(
            self._blank_top_row,
            text="BRANCO",
            font=("Segoe UI", 8, "bold"),
            fg="#F8FAFC",
            bg="#1E293B",
            anchor="w",
            cursor="hand2",
        )
        self._lbl_blank_title.pack(side="left", fill="x", expand=True)

        self._blank_vals_row = tk.Frame(self._btn_blank, bg="#1E293B", cursor="hand2")
        self._blank_vals_row.pack(fill="x", expand=True)

        self._lbl_blank_rem = tk.Label(
            self._blank_vals_row,
            text="15",
            font=("Segoe UI", 14, "bold"),
            fg="#FFFFFF",
            bg="#1E293B",
            anchor="w",
            cursor="hand2",
        )
        self._lbl_blank_rem.pack(side="left")

        self._lbl_blank_sub = tk.Label(
            self._blank_vals_row,
            text="(0/15)",
            font=("Segoe UI", 8, "bold"),
            fg="#94A3B8",
            bg="#1E293B",
            anchor="w",
            cursor="hand2",
        )
        self._lbl_blank_sub.pack(side="left", padx=(4, 0), pady=(4, 0))

        self._btn_blank_ok = tk.Button(
            self._blank_vals_row,
            text="OK",
            font=("Segoe UI", 11, "bold"),
            fg="#FFFFFF",
            bg="#16A34A",
            activebackground="#15803D",
            activeforeground="#FFFFFF",
            bd=0,
            padx=12,
            pady=2,
            cursor="hand2",
            command=self._handle_blank_ok_click,
        )

        for blank_w in (
            self._btn_blank,
            self._blank_top_row,
            self._blank_ball_canvas,
            self._lbl_blank_title,
            self._blank_vals_row,
            self._lbl_blank_rem,
            self._lbl_blank_sub,
        ):
            blank_w.bind("<Button-1>", self._handle_blank_click)

        # Botão compacto para abrir/focar o painel principal
        self._btn_open = tk.Button(
            top_row,
            text="Painel",
            font=("Segoe UI", 8, "bold"),
            fg="#E2E8F0",
            bg="#1E293B",
            activebackground="#334155",
            activeforeground="#FFFFFF",
            bd=0,
            padx=8,
            pady=4,
            cursor="hand2",
            command=self._on_open_main,
        )
        self._btn_open.pack(side="right", anchor="n", padx=(4, 0))

        # Linha inferior: status + ações rápidas (OK / Excluir Combine)
        bottom_row = tk.Frame(self._body, bg="#0F172A")
        bottom_row.pack(fill="x", pady=(3, 0))
        self._bottom_row = bottom_row

        self._lbl_status = tk.Label(
            bottom_row,
            text="SEQUÊNCIA OK • AGUARDANDO",
            font=("Segoe UI", 8, "bold"),
            fg="#4ADE80",
            bg="#0F172A",
            anchor="w",
        )
        self._lbl_status.pack(side="left", fill="x", expand=True)

        self._btn_del_combine = tk.Button(
            bottom_row,
            text="Excluir Combine",
            font=("Segoe UI", 8, "bold"),
            fg="#FFFFFF",
            bg="#D97706",
            activebackground="#B45309",
            activeforeground="#FFFFFF",
            bd=0,
            padx=8,
            pady=2,
            cursor="hand2",
            command=self._handle_delete_combine,
        )

        self._btn_fix = tk.Button(
            bottom_row,
            text="Corrigir",
            font=("Segoe UI", 8, "bold"),
            fg="#FFFFFF",
            bg="#16A34A",
            activebackground="#15803D",
            activeforeground="#FFFFFF",
            bd=0,
            padx=10,
            pady=2,
            cursor="hand2",
            command=self._handle_correct_sequence,
        )

        self._btn_repeat = tk.Button(
            bottom_row,
            text="Repetir",
            font=("Segoe UI", 8, "bold"),
            fg="#FFFFFF",
            bg="#DC2626",
            activebackground="#B91C1C",
            activeforeground="#FFFFFF",
            bd=0,
            padx=10,
            pady=2,
            cursor="hand2",
            command=self._handle_repeat_sample,
        )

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
        if is_error:
            border = "#EF4444"
            bg = "#450A0A"
            accent = "#EF4444"
            title_fg = "#FECACA"
            prev_fg = "#FEE2E2"
            curr_fg = "#FCA5A5"
            total_fg = "#FED7AA"
            badge_bg = "#991B1B"
            badge_fg = "#FFFFFF"
            divider = "#7F1D1D"
            btn_bg = "#7F1D1D"
            status_fg = "#FCA5A5"
        elif is_pending:
            border = "#F59E0B"
            bg = "#1F1606"
            accent = "#F59E0B"
            title_fg = "#FDE68A"
            prev_fg = "#FEF3C7"
            curr_fg = "#FBBF24"
            total_fg = "#38BDF8"
            badge_bg = "#B45309"
            badge_fg = "#FEF3C7"
            divider = "#78350F"
            btn_bg = "#451A03"
            status_fg = "#FBBF24"
        else:
            border = "#22C55E"
            bg = "#0F172A"
            accent = "#22C55E"
            title_fg = "#94A3B8"
            prev_fg = "#E2E8F0"
            curr_fg = "#4ADE80"
            total_fg = "#38BDF8"
            badge_bg = "#065F46"
            badge_fg = "#D1FAE5"
            divider = "#334155"
            btn_bg = "#1E293B"
            status_fg = "#4ADE80"

        self._outer.configure(bg=border)
        for frame in (
            self._inner,
            self._body,
            self._top_row,
            self._bottom_row,
            self._prev_col,
            self._curr_col,
            self._curr_header,
            self._total_col,
        ):
            frame.configure(bg=bg)

        self._accent.configure(bg=accent)
        self._divider.configure(bg=divider)
        self._divider2.configure(bg=divider)
        self._divider3.configure(bg=divider)
        self._lbl_prev_title.configure(bg=bg, fg=title_fg)
        self._lbl_prev_val.configure(bg=bg, fg=prev_fg)
        self._lbl_curr_title.configure(bg=bg, fg=title_fg)
        self._lbl_curr_val.configure(bg=bg, fg=curr_fg)
        self._lbl_total_title.configure(bg=bg, fg=title_fg)
        self._lbl_total_val.configure(bg=bg, fg=total_fg)
        self._lbl_count_badge.configure(bg=badge_bg, fg=badge_fg)
        self._lbl_status.configure(bg=bg, fg=status_fg)
        self._btn_open.configure(bg=btn_bg)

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
        """Atualiza números, total de arquivos da pasta, Branco, ações rápidas e tremor."""
        self._lbl_prev_val.configure(text=previous_sample or "-")
        self._lbl_curr_val.configure(text=current_sample or "-")
        self._lbl_count_badge.configure(text=f"{file_count}/{expected_label}")
        self._lbl_total_val.configure(text=str(total_folder_files))

        self.set_blank_state(blank_interval, blank_since, blank_remaining)

        max_len = 36 if (has_error or extra_count > 0 or has_repeat_problem) else 62
        self._lbl_status.configure(text=status_text[:max_len])

        # Fluxo em etapas: 1º Excluir Combine; só depois mostra Repetir / Corrigir
        if extra_count > 0:
            self._btn_del_combine.configure(text=f"Excluir Combine ({extra_count})")
            if not self._btn_del_combine.winfo_ismapped():
                self._btn_del_combine.pack(side="right", padx=(4, 0))
            if self._btn_repeat.winfo_ismapped():
                self._btn_repeat.pack_forget()
            if self._btn_fix.winfo_ismapped():
                self._btn_fix.pack_forget()
        else:
            if self._btn_del_combine.winfo_ismapped():
                self._btn_del_combine.pack_forget()

            if has_repeat_problem:
                if not self._btn_repeat.winfo_ismapped():
                    self._btn_repeat.pack(side="right", padx=(4, 0))
            else:
                if self._btn_repeat.winfo_ismapped():
                    self._btn_repeat.pack_forget()

            fix_visible = has_error if show_fix_button is None else bool(show_fix_button)
            if fix_visible:
                if not self._btn_fix.winfo_ismapped():
                    self._btn_fix.pack(side="right", padx=(4, 0))
            else:
                if self._btn_fix.winfo_ismapped():
                    self._btn_fix.pack_forget()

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
            self._divider3.pack(side="left", fill="y", padx=4, pady=2, before=self._btn_open)
        if not self._btn_blank.winfo_ismapped():
            self._btn_blank.pack(side="left", fill="y", padx=(4, 4), pady=1, before=self._btn_open)

        self._lbl_blank_rem.configure(text=str(self._blank_remaining))
        self._lbl_blank_sub.configure(text=f"({self._blank_since}/{self._blank_interval})")
        should_pulse = self._blank_remaining <= 0

        if should_pulse:
            self._lbl_blank_title.configure(text="FAZER BRANCO")
            if not self._btn_blank_ok.winfo_ismapped():
                self._btn_blank_ok.pack(side="right", padx=(4, 0))
            if not self._blank_pulsing:
                self._blank_pulsing = True
                self._blank_pulse_phase = True
                self._apply_blank_theme()
                self._schedule_blank_pulse()
            else:
                self._apply_blank_theme()
        else:
            self._lbl_blank_title.configure(text="BRANCO")
            if self._btn_blank_ok.winfo_ismapped():
                self._btn_blank_ok.pack_forget()
            self._blank_pulsing = False
            self._blank_pulse_phase = False
            self._cancel_blank_pulse()
            self._apply_blank_theme()

    def _apply_blank_theme(self) -> None:
        if self._blank_pulsing and self._blank_pulse_phase:
            bg = "#FEF08A"
            border = "#FFFFFF"
            title_fg = "#78350F"
            rem_fg = "#7C2D12"
            sub_fg = "#92400E"
            ball_fill = "#FFFFFF"
            ball_outline = "#D97706"
            ball_width = 2
        elif self._blank_pulsing:
            bg = "#D97706"
            border = "#FDE047"
            title_fg = "#FFFFFF"
            rem_fg = "#FFFFFF"
            sub_fg = "#FEF3C7"
            ball_fill = "#FFFFFF"
            ball_outline = "#FEF08A"
            ball_width = 1.5
        else:
            bg = "#1E293B"
            border = "#64748B"
            title_fg = "#F8FAFC"
            rem_fg = "#FFFFFF"
            sub_fg = "#94A3B8"
            ball_fill = "#FFFFFF"
            ball_outline = "#CBD5E1"
            ball_width = 1

        self._btn_blank.configure(bg=bg, highlightbackground=border)
        self._blank_top_row.configure(bg=bg)
        self._blank_vals_row.configure(bg=bg)
        self._blank_ball_canvas.configure(bg=bg)
        self._blank_ball_canvas.itemconfigure(
            self._blank_ball_id, fill=ball_fill, outline=ball_outline, width=ball_width
        )
        self._lbl_blank_title.configure(bg=bg, fg=title_fg)
        self._lbl_blank_rem.configure(bg=bg, fg=rem_fg)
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
