# Caixa flutuante legível — Fase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Redesenhar a caixa flutuante para leitura rápida: número da amostra grande, frase de status legível, ação de erro em destaque e Branco com barra de progresso.

**Architecture:** Reescrever o layout de `FloatingMonitorWidget` mantendo a API pública (`update_state`, `set_blank_state`, `trigger_shake`, callbacks do construtor). Os textos de status passam a ser montados em frases com inicial maiúscula em `ui_main._render_result`.

**Tech Stack:** Python 3.12, tkinter, `unittest`.

**Spec:** a proposta aprovada na conversa (maquete "caixa flutuante em três estados"). Fases seguintes, fora deste plano: painel em abas (Monitor e Configuração).

## Global Constraints

- Mesma identidade: fundo `#0F172A`, estados verde `#22C55E`, âmbar `#F59E0B`, vermelho `#EF4444`; fonte Segoe UI.
- Nenhuma fonte abaixo de 9 pt. Janela opaca (alpha 1.0). Sem barra colorida de um lado só.
- API pública do widget inalterada; `ui_main.py` só muda os textos de status.
- Comportamento aprovado mantido: OK do Branco zera sem confirmação; clique na área do Branco abre a confirmação Sim/Não; combine antes de Repetir.
- Testes: `python -m unittest discover -s tests -q`. Testes com Tk pulam se não houver display.

## Review Focus

- Mensagem de status longa (40+ caracteres) aparece inteira, sem corte.
- Branco com intervalo 0 some sem deixar vão; intervalo maior que o lido mostra a barra proporcional.
- Erro e Branco no limite ao mesmo tempo: o botão de ação do erro e o OK ficam visíveis juntos.
- Arrastar a caixa e o tremor no erro continuam funcionando.

---

### Task 1: Novo layout da caixa flutuante

**Files:**
- Modify: `sample_monitor/ui_floating.py` (reescrita do layout; mesma API)
- Modify: `sample_monitor/ui_main.py` (textos de status em `_render_result`)
- Test: `tests/test_floating.py`, `tests/test_app_status.py`

**Interfaces:**
- Consumes: `FloatingMonitorWidget.update_state(...)` e `set_blank_state(interval, since, remaining)` como hoje.
- Produces: atributos usados pelos testes: `_lbl_curr_val`, `_lbl_status`, `_btn_del_combine`, `_btn_blank`, `_btn_blank_ok`, `_blank_vals_row`, `_blank_bar` (Canvas de 120 px) e `_blank_bar_fill` (id do retângulo).

- [ ] **Step 1: Testes que falham** em `tests/test_floating.py`:
  - `test_no_font_below_9pt`: percorre todos os widgets com opção `font` e exige `Font(font=...).actual()["size"] >= 9`.
  - `test_window_is_opaque`: `float(widget.attributes("-alpha")) == 1.0`.
  - `test_hero_sample_font_at_least_28pt`: `_lbl_curr_val`.
  - `test_error_action_button_is_prominent`: `update_state(..., has_error=True, extra_count=1, ...)`; `_btn_del_combine` mapeado e fonte ≥ 10 pt.
  - `test_long_status_text_is_not_truncated`: texto de 45 caracteres em erro volta igual em `_lbl_status.cget("text")`.
  - `test_blank_bar_is_proportional`: `set_blank_state(10, 5, 5)` deixa `coords(_blank_bar_fill)[2] == 60`; `set_blank_state(10, 12, 0)` limita em 120.
  - `test_error_and_blank_due_show_both_actions`: erro com combine mais `set_blank_state(3, 3, 0)`; `_btn_del_combine` e `_btn_blank_ok` mapeados.
- [ ] **Step 2: Rodar** `python -m unittest tests.test_floating -q`. Esperado: falhas (fonte 8 pt, alpha 0.96, truncamento etc.).
- [ ] **Step 3: Testes de status** em `tests/test_app_status.py` (app real, pasta temporária, `custom_min/max=3`, `first_block`, caixa criada com `_ensure_floating_widget()`):
  - combine presente: `_lbl_status` = `"Erro: 1 arquivo combine na pasta"`.
  - amostra 1001 com 2 de 3 arquivos: `"Lendo 1001 (2/3) · aguardando"`.
  - 2 amostras completas: `"Em sequência · 2 concluídas"`.
- [ ] **Step 4: Rodar** `python -m unittest tests.test_app_status -q`. Esperado: falha (textos ainda em caixa alta).
- [ ] **Step 5: Reescrever** `ui_floating.py`: largura 640 e altura 112; três colunas (amostra atual com selo `n/total` e número de 30 pt; status com frase de 11 pt, linha secundária `Anterior X · N arquivos na pasta` e, em erro, os botões Excluir combine, Repetir e Corrigir com fonte 10 pt; Branco com título, barra de 120 px e `x de y`, ou OK grande no limite) mais o botão Painel. Sem barra lateral; borda de 2 px e tom do fundo indicam o estado. Manter `trigger_shake`, o pulso do Branco, o arrasto e a confirmação ao clicar na área do Branco.
- [ ] **Step 6: Ajustar** em `ui_main._render_result` os textos: `"Erro: N arquivo(s) combine na pasta"`, `"Erro: <título do alerta>"`, `"Erro no painel (N) · X concluídas"`, `"Corrigido · X concluídas (Y arquivos)"`, `"Lote completo · X concluídas"`, `"Lendo ID (n/total) · aguardando"`, `"<Automático|Em sequência> · aguardando arquivos"`, `"<Automático|Em sequência> · X concluídas"`.
- [ ] **Step 7: Rodar** `python -m unittest discover -s tests -q`. Esperado: tudo OK.
- [ ] **Step 8: Conferir visualmente** os três estados com o script de captura e ler as imagens.
- [ ] **Step 9: Commit** `git add sample_monitor/ui_floating.py sample_monitor/ui_main.py tests/test_floating.py tests/test_app_status.py docs/superpowers/plans/2026-12-10-caixa-flutuante.md` e `git commit -m "feat: caixa flutuante com leitura mais clara"`.
