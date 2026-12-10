"""Diálogos modais Sim / Não usados pelo painel principal."""

from __future__ import annotations

import tkinter as tk

_BG = "#0F172A"


class ConfirmDialog(tk.Toplevel):
    """Base de diálogo Sim / Não. Abre modal e só retorna depois que o usuário escolhe."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        title: str,
        heading: str,
        body: str,
        yes_text: str = "Sim",
        yes_bg: str = "#16A34A",
        yes_active_bg: str = "#15803D",
        show_ball: bool = False,
    ) -> None:
        super().__init__(master)
        self.confirmed = False
        self.title(title)
        self.resizable(False, False)
        # Os diálogos também nascem na caixa flutuante, com o painel minimizado: um diálogo
        # "transient" de janela minimizada fica invisível e trava o app. Só vincula se o painel
        # estiver à vista, e fica sempre acima da caixa flutuante (que é topmost).
        master_visible = bool(master.winfo_viewable()) and master.winfo_toplevel().state() == "normal"
        if master_visible:
            self.transient(master)
        self.attributes("-topmost", True)
        self.configure(bg=_BG)

        frame = tk.Frame(self, bg=_BG, padx=20, pady=18)
        frame.pack(fill="both", expand=True)

        if show_ball:
            header = tk.Frame(frame, bg=_BG)
            header.pack(fill="x")
            ball = tk.Canvas(header, width=18, height=18, bg=_BG, highlightthickness=0, bd=0)
            ball.pack(side="left", padx=(0, 8))
            ball.create_oval(2, 2, 16, 16, fill="#FFFFFF", outline="#CBD5E1", width=1.2)
            heading_parent: tk.Misc = header
            heading_font = ("Segoe UI", 11, "bold")
            heading_pack = {"side": "left", "fill": "x"}
            body_pady = (10, 16)
        else:
            heading_parent = frame
            heading_font = ("Segoe UI", 12, "bold")
            heading_pack = {"fill": "x"}
            body_pady = (8, 16)

        tk.Label(
            heading_parent,
            text=heading,
            font=heading_font,
            fg="#F8FAFC",
            bg=_BG,
            anchor="w",
        ).pack(**heading_pack)

        tk.Label(
            frame,
            text=body,
            font=("Segoe UI", 9),
            fg="#CBD5E1",
            bg=_BG,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=body_pady)

        btn_row = tk.Frame(frame, bg=_BG)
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
            text=yes_text,
            font=("Segoe UI", 10, "bold"),
            fg="#FFFFFF",
            bg=yes_bg,
            activebackground=yes_active_bg,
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
        if master_visible:
            px = master.winfo_rootx() + (master.winfo_width() - self.winfo_width()) // 2
            py = master.winfo_rooty() + (master.winfo_height() - self.winfo_height()) // 2
        else:
            px = (self.winfo_screenwidth() - self.winfo_width()) // 2
            py = (self.winfo_screenheight() - self.winfo_height()) // 3
        self.geometry(f"+{max(20, px)}+{max(20, py)}")
        self.lift()
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass
        self.focus_force()
        self.wait_window(self)

    def _choose_yes(self) -> None:
        self.confirmed = True
        self.destroy()

    def _choose_no(self) -> None:
        self.confirmed = False
        self.destroy()


class ConfirmResetDialog(ConfirmDialog):
    """Confirma o reset da contagem."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(
            master,
            title="Confirmar Reset",
            heading="Deseja resetar a contagem?",
            body=(
                "Isso irá limpar os alertas atuais e reiniciar a sequência\n"
                "a partir do início do lote configurado."
            ),
            yes_bg="#EF4444",
            yes_active_bg="#DC2626",
        )


class ConfirmRepeatDialog(ConfirmDialog):
    """Confirma a exclusão dos arquivos de uma amostra com quantidade errada."""

    def __init__(self, master: tk.Misc, sample_id: str, file_count: int, expected_label: str) -> None:
        super().__init__(
            master,
            title="Repetir Amostra",
            heading=f"Deseja excluir os arquivos da amostra {sample_id}?",
            body=(
                f"A amostra {sample_id} ficou com {file_count} arquivo(s) (esperado: {expected_label}).\n"
                "Ao escolher Sim, esses arquivos serão enviados para a Lixeira e a contagem "
                "voltará para a amostra anterior até refazer a leitura."
            ),
            yes_bg="#DC2626",
            yes_active_bg="#B91C1C",
        )


class ConfirmRepeatManyDialog(ConfirmDialog):
    """Confirma a exclusão dos arquivos de várias amostras com quantidade errada, listando até 6."""

    def __init__(self, master: tk.Misc, items: tuple[tuple[str, int], ...], expected_label: str) -> None:
        shown = items[:6]
        lines = "\n".join(f"• Amostra {sample_id} — {count} arquivo(s)" for sample_id, count in shown)
        if len(items) > len(shown):
            lines += f"\n… e mais {len(items) - len(shown)}"
        super().__init__(
            master,
            title="Repetir Amostras",
            heading=f"Deseja excluir os arquivos de {len(items)} amostras?",
            body=(
                f"{lines}\n\nEsperado: {expected_label} arquivo(s) por amostra.\n"
                "Ao escolher Sim, esses arquivos serão enviados para a Lixeira e a contagem "
                "voltará para antes delas até refazer a leitura."
            ),
            yes_bg="#DC2626",
            yes_active_bg="#B91C1C",
        )


class ConfirmCombineDialog(ConfirmDialog):
    """Confirma a exclusão dos arquivos combine, listando até 6 nomes."""

    def __init__(self, master: tk.Misc, filenames: tuple[str, ...]) -> None:
        shown = filenames[:6]
        names = "\n".join(f"• {name}" for name in shown)
        if len(filenames) > len(shown):
            names += f"\n… e mais {len(filenames) - len(shown)}"
        plural = len(filenames) != 1
        super().__init__(
            master,
            title="Excluir Combine",
            heading="Deseja excluir os arquivos combine?" if plural else "Deseja excluir o arquivo combine?",
            body=f"{names}\n\nAo escolher Sim, serão enviados para a Lixeira.",
            yes_bg="#D97706",
            yes_active_bg="#B45309",
        )


class ConfirmBlankDialog(ConfirmDialog):
    """Confirma a leitura do Branco e o reinício da contagem."""

    def __init__(self, master: tk.Misc, since_blank: int, interval: int) -> None:
        super().__init__(
            master,
            title="Confirmar Branco",
            heading="Confirmar a contagem de amostra para o próximo branco?",
            body=(
                f"Amostras lidas desde o último branco: {since_blank} de {interval}.\n"
                f"Ao confirmar Sim, a contagem voltará para {interval} amostra(s)."
            ),
            show_ball=True,
        )
