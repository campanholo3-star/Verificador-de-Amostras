"""Widget flutuante retangular horizontal, movível na tela, com alerta visual, tremor e ações rápidas."""

from __future__ import annotations

import tkinter as tk
from typing import Callable


class FloatingMonitorWidget(tk.Toplevel):
    """Caixa flutuante horizontal sempre visível durante o monitoramento."""

    WIDTH = 456
    HEIGHT = 106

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
        initial_x: int | None = None,
        initial_y: int | None = None,
    ) -> None:
        super().__init__(master)
        self._on_open_main = on_open_main
        self._on_position_changed = on_position_changed
        self._on_correct_sequence = on_correct_sequence
        self._on_delete_combine = on_delete_combine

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

    def _handle_delete_combine(self) -> None:
        if self._on_delete_combine is not None:
            self._on_delete_combine()

    def _handle_correct_sequence(self) -> None:
        if self._on_correct_sequence is not None:
            self._on_correct_sequence()

    def _bind_drag(self, widget: tk.Misc) -> None:
        if widget in (self._btn_open, self._btn_fix, self._btn_del_combine):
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

    def _apply_theme(self, is_error: bool) -> None:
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
        force_shake: bool = False,
    ) -> None:
        """Atualiza números, total de arquivos da pasta, ações rápidas e tremor."""
        self._lbl_prev_val.configure(text=previous_sample or "-")
        self._lbl_curr_val.configure(text=current_sample or "-")
        self._lbl_count_badge.configure(text=f"{file_count}/{expected_label}")
        self._lbl_total_val.configure(text=str(total_folder_files))

        max_len = 32 if (has_error or extra_count > 0) else 56
        self._lbl_status.configure(text=status_text[:max_len])

        if extra_count > 0:
            self._btn_del_combine.configure(text=f"Excluir Combine ({extra_count})")
            if not self._btn_del_combine.winfo_ismapped():
                self._btn_del_combine.pack(side="right", padx=(4, 0))
        else:
            if self._btn_del_combine.winfo_ismapped():
                self._btn_del_combine.pack_forget()

        if has_error:
            if not self._btn_fix.winfo_ismapped():
                self._btn_fix.pack(side="right", padx=(4, 0))
        else:
            if self._btn_fix.winfo_ismapped():
                self._btn_fix.pack_forget()

        became_error = has_error and not self._has_error
        self._has_error = has_error
        self._apply_theme(is_error=has_error)

        if has_error:
            if became_error or force_shake:
                self.trigger_shake()
            self._schedule_repeat_shake()
        else:
            self._cancel_repeat_shake()
            self._stop_shake()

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

    def _cancel_repeat_shake(self) -> None:
        if self._repeat_shake_after_id is not None:
            try:
                self.after_cancel(self._repeat_shake_after_id)
            except tk.TclError:
                pass
            self._repeat_shake_after_id = None

    def destroy(self) -> None:
        self._cancel_repeat_shake()
        self._stop_shake()
        super().destroy()
