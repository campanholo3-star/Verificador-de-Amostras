# Melhorias do Verificador de Amostras Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tornar o controle do Branco confiável entre reinicializações, avisar quando o limite é atingido, e reduzir duplicação e acoplamento na interface.

**Architecture:** Lógica nova e testável vai para funções puras em `sample_monitor/config.py` (já guarda `compute_blank_progress`). A interface só chama essas funções. Os quatro diálogos Sim/Não, hoje copiados, passam a herdar de uma base única em `sample_monitor/dialogs.py`.

**Tech Stack:** Python 3.12, tkinter, `unittest` (pytest não está instalado), PyInstaller 6.22 para o `.exe`.

**Spec:** não há documento separado. Os requisitos são a seção "Contexto e sugestões" abaixo e o comportamento já aprovado nesta conversa (OK do Branco, aviso do combine, Repetir).

## Contexto e sugestões

Pontos fracos confirmados no código de hoje:

1. `_blank_baseline_completed` só existe em memória (`ui_main.py`, `__init__`). Ao fechar e reabrir o app com uma pasta já cheia, a base volta a 0 e o Branco acusa "FAZER BRANCO" na hora.
2. O alerta sonoro só toca para erros. Quando o Branco chega ao limite, só o botão pisca.
3. `_refresh_blank_ui_only` em `ui_main.py` escreve em atributos privados do widget (`_blank_interval`, `_blank_since`, `_blank_remaining`).
4. `ui_main.py` tem 4 classes de diálogo quase idênticas (`ConfirmResetDialog`, `ConfirmRepeatDialog`, `ConfirmCombineDialog`, `ConfirmBlankDialog`).
5. O `.exe` foi gerado à mão. O `.spec` está no `.gitignore`, então outra máquina não consegue reproduzir o build.

Fora deste plano (decisão sua): parar de versionar o `.exe` (13 MB a cada commit), e exportar um relatório CSV da sessão.

## Global Constraints

- Python 3.12; só biblioteca padrão e tkinter. Pillow continua opcional.
- Testes rodam com `python -m unittest discover -s tests -q`.
- Texto da interface em português do Brasil.
- Não mudar o comportamento já aprovado: OK do Branco zera sem confirmação; combine é tratado antes do Repetir; Repetir age só na amostra mais recente com problema; arquivos vão para a Lixeira, nunca exclusão permanente; o contador do Branco só conta amostras completas.
- Testes que abrem janela Tk devem ser pulados (`unittest.SkipTest`) quando não houver display.

## Review Focus

- Pasta diferente da salva na sessão anterior: a base salva não pode ser aplicada (deve valer 0).
- `config.json` antigo, sem os campos novos (como o atual): carrega sem erro, com valores padrão.
- Intervalo reduzido abaixo do já lido (ex.: 15 para 5 com 8 lidas): o aviso toca uma vez, não a cada análise.
- Intervalo 0 (desativado): sem som, sem botão OK, sem aviso.
- Caminho da pasta digitado de formas diferentes (`C:/x/y`, `C:\x\y\`): conta como a mesma pasta.

---

### Task 1: Guardar a base do Branco entre sessões

**Files:**
- Modify: `sample_monitor/config.py` (campos em `AppSettings`, nova função)
- Modify: `sample_monitor/ui_main.py` (`__init__`, `_save_current_settings`, `_reset_blank_direct`, `_confirm_blank_reset`, reset de contagem)
- Create: `tests/test_config.py`

**Interfaces:**
- Produces: `AppSettings.blank_baseline_completed: int = 0`, `AppSettings.blank_baseline_folder: str = ""`.
- Produces: `resolve_blank_baseline(saved_baseline: int, saved_folder: str, current_folder: str) -> int`.

- [ ] **Step 1: Escrever os testes que falham** em `tests/test_config.py`, classe `BlankBaselineTests`:
  - `test_same_folder_keeps_saved_baseline`: `resolve_blank_baseline(8, "C:/x/y", "C:/x/y") == 8`
  - `test_different_folder_returns_zero`: `resolve_blank_baseline(8, "C:/x/y", "C:/x/z") == 0`
  - `test_path_spelling_is_normalized`: `resolve_blank_baseline(8, "C:/x/y", "C:\\x\\y\\") == 8`
  - `test_empty_saved_folder_returns_zero`: `resolve_blank_baseline(8, "", "C:/x/y") == 0`
  - `test_negative_saved_baseline_returns_zero`: `resolve_blank_baseline(-3, "C:/x/y", "C:/x/y") == 0`
  - `test_old_config_without_new_fields_loads`: grava um JSON só com `{"start_sample": "1000"}` em arquivo temporário; `load_settings(path)` devolve `blank_baseline_completed == 0` e `blank_baseline_folder == ""`.
  - `test_new_fields_round_trip`: `save_settings` e `load_settings` preservam `blank_baseline_completed=5`, `blank_baseline_folder="C:/x/y"`.
- [ ] **Step 2: Rodar** `python -m unittest tests.test_config -q`. Esperado: falha por `resolve_blank_baseline` e campos inexistentes.
- [ ] **Step 3: Implementar** em `config.py` os dois campos e `resolve_blank_baseline`. Normalizar com `os.path.normcase(os.path.normpath(...))`; devolver 0 se a pasta salva for vazia, se as pastas diferirem ou se a base for negativa.
- [ ] **Step 4: Rodar** `python -m unittest tests.test_config -q`. Esperado: OK.
- [ ] **Step 5: Ligar na interface.** Em `SampleVerifierApp.__init__`, iniciar `_blank_baseline_completed` com `resolve_blank_baseline(settings.blank_baseline_completed, settings.blank_baseline_folder, settings.folder_path)`. Em `_current_settings`/`_save_current_settings`, gravar `blank_baseline_completed = self._blank_baseline_completed` e `blank_baseline_folder = self._clean_folder_str()`. Gravar também quando o OK ou "Confirmar Branco" mudam a base, e no reset de contagem (base 0).
- [ ] **Step 6: Verificar à mão** com `python app.py`: pasta de teste com amostras, apertar OK do Branco, fechar, reabrir. Esperado: contador continua zerado, sem "FAZER BRANCO".
- [ ] **Step 7: Commit** `git add sample_monitor/config.py sample_monitor/ui_main.py tests/test_config.py` e `git commit -m "feat: persiste a base do Branco entre sessoes"`.

### Task 2: Avisar quando o limite do Branco é atingido

**Files:**
- Modify: `sample_monitor/config.py`, `sample_monitor/ui_main.py` (`_render_result`)
- Test: `tests/test_config.py`

**Interfaces:**
- Consumes: `compute_blank_progress` (já existe).
- Produces: `blank_limit_reached(interval: int, remaining: int, already_alerted: bool) -> bool`.

- [ ] **Step 1: Escrever os testes que falham**, classe `BlankLimitTests`:
  - `test_alerts_when_remaining_hits_zero`: `blank_limit_reached(15, 0, False) is True`
  - `test_does_not_repeat_after_alert`: `blank_limit_reached(15, 0, True) is False`
  - `test_no_alert_while_remaining`: `blank_limit_reached(15, 3, False) is False`
  - `test_disabled_interval_never_alerts`: `blank_limit_reached(0, 0, False) is False`
  - `test_lowered_interval_alerts_once`: `blank_limit_reached(5, 0, False) is True` e depois `blank_limit_reached(5, 0, True) is False`
- [ ] **Step 2: Rodar** `python -m unittest tests.test_config.BlankLimitTests -q`. Esperado: falha, função inexistente.
- [ ] **Step 3: Implementar** `blank_limit_reached` em `config.py`: verdadeiro só se `interval > 0`, `remaining <= 0` e não houve alerta ainda.
- [ ] **Step 4: Rodar** os mesmos testes. Esperado: OK.
- [ ] **Step 5: Ligar na interface.** `SampleVerifierApp` ganha `self._blank_alerted: bool = False`. Em `_render_result`, se `blank_limit_reached(...)` for verdadeiro, marcar `_blank_alerted = True`, tocar `_play_alert_sound()` quando `var_sound` estiver ligado e o monitor estiver ON, e chamar `self._floating.trigger_shake()`. Voltar `_blank_alerted` para `False` sempre que `blank_remaining > 0` (OK, confirmação, reset ou intervalo maior).
- [ ] **Step 6: Commit** `git commit -m "feat: avisa com som e tremor quando o Branco atinge o limite"` (adicionando `config.py`, `ui_main.py`, `tests/test_config.py`).

### Task 3: Método público para o estado do Branco no widget flutuante

**Files:**
- Modify: `sample_monitor/ui_floating.py`, `sample_monitor/ui_main.py` (`_refresh_blank_ui_only`)
- Create: `tests/test_floating.py`

**Interfaces:**
- Produces: `FloatingMonitorWidget.set_blank_state(interval: int, since: int, remaining: int) -> None`, que grava os três valores e redesenha o bloco do Branco.

- [ ] **Step 1: Escrever os testes que falham** em `tests/test_floating.py` (cria `tk.Tk()` oculto no `setUp`, pula o teste em `tk.TclError`, destrói no `tearDown`):
  - `test_ok_button_visible_at_limit`: `set_blank_state(15, 15, 0)`, `update()`; `widget._btn_blank_ok.winfo_ismapped()` é verdadeiro e `winfo_x() + winfo_width() <= widget._blank_vals_row.winfo_width()`.
  - `test_ok_button_hidden_before_limit`: `set_blank_state(15, 3, 12)`; o OK não está mapeado.
  - `test_disabled_interval_hides_blank_block`: `set_blank_state(0, 0, 0)`; `widget._btn_blank.winfo_ismapped()` é falso.
- [ ] **Step 2: Rodar** `python -m unittest tests.test_floating -q`. Esperado: falha, método inexistente.
- [ ] **Step 3: Implementar** `set_blank_state` em `ui_floating.py` (valores com `max(0, int(...))`, depois `_update_blank_display()`). `update_state` passa a chamá-lo em vez de repetir as três atribuições.
- [ ] **Step 4: Trocar** o corpo de `_refresh_blank_ui_only` em `ui_main.py` para `self._floating.set_blank_state(interval, since_blank, remaining)`.
- [ ] **Step 5: Rodar** `python -m unittest discover -s tests -q`. Esperado: tudo OK.
- [ ] **Step 6: Commit** `git commit -m "refactor: set_blank_state publico no widget flutuante"`.

### Task 4: Um só diálogo Sim/Não

**Files:**
- Create: `sample_monitor/dialogs.py`
- Modify: `sample_monitor/ui_main.py` (remover as 4 classes; importar de `dialogs`)
- Test: `tests/test_dialogs.py`

**Interfaces:**
- Produces: `ConfirmDialog(master: tk.Misc, *, title: str, heading: str, body: str, yes_text: str = "Sim", yes_bg: str = "#16A34A", show_ball: bool = False)` com atributo `confirmed: bool` e métodos `_choose_yes()` e `_choose_no()`; abre modal e só retorna ao fechar.
- Produces: `ConfirmResetDialog(master)`, `ConfirmRepeatDialog(master, sample_id: str, file_count: int, expected_label: str)`, `ConfirmCombineDialog(master, filenames: tuple[str, ...])`, `ConfirmBlankDialog(master, since_blank: int, interval: int)`, todas subclasses de `ConfirmDialog` com a mesma assinatura de hoje, para que os pontos de chamada não mudem. Textos e cores movidos sem alteração.

- [ ] **Step 1: Escrever os testes que falham** em `tests/test_dialogs.py` (mesmo padrão de Tk oculto e `SkipTest`). Para cada uma das 4 subclasses: agenda `root.after(50, ...)` para localizar o `Toplevel` e chamar `_choose_yes`, e confirma `dialog.confirmed is True`. Mais dois testes: `test_no_returns_false` (agenda `_choose_no`) e `test_escape_returns_false` (agenda `event_generate("<Escape>")` no diálogo).
- [ ] **Step 2: Rodar** `python -m unittest tests.test_dialogs -q`. Esperado: falha, módulo inexistente.
- [ ] **Step 3: Implementar** `dialogs.py`: layout, botões Não/Sim, centralização sobre o `master`, `grab_set`, `Escape` e fechar a janela contam como Não. Copiar o texto de cada diálogo atual para sua subclasse.
- [ ] **Step 4: Remover** as 4 classes de `ui_main.py` e importar de `sample_monitor.dialogs`. Os testes novos usam o mesmo caminho de import.
- [ ] **Step 5: Rodar** `python -m unittest discover -s tests -q`. Esperado: tudo OK.
- [ ] **Step 6: Verificar à mão** com `python app.py`: abrir cada aviso (Reset, Repetir, Combine, Confirmar Branco) e conferir texto e cor do botão Sim.
- [ ] **Step 7: Commit** `git commit -m "refactor: base unica para os dialogos Sim/Nao"`.

### Task 5: Build do `.exe` reproduzível

**Files:**
- Create: `Gerar_Executavel.bat`
- Modify: `README.md` (uma seção "Gerar o executável")

- [ ] **Step 1: Escrever `Gerar_Executavel.bat`**: roda `python -m PyInstaller --noconfirm --onefile --windowed --name "Verificador de Amostras" --icon verificador.ico --add-data "verificador.ico;." app.py` (mesmas exclusões do `.spec` atual via `--exclude-module`), copia `dist\Verificador de Amostras.exe` para a raiz e imprime o tamanho e a data do arquivo.
- [ ] **Step 2: Rodar** o `.bat`. Esperado: `.exe` novo na raiz com data de agora.
- [ ] **Step 3: Verificar** que o `.exe` abre e fica rodando (abrir, esperar 5 s, encerrar) sem mensagem de erro.
- [ ] **Step 4: Documentar** o uso no `README.md`.
- [ ] **Step 5: Commit** `git add Gerar_Executavel.bat README.md` e `git commit -m "chore: script de build do executavel"`.

---

## Self-Review

- **Cobertura:** os cinco pontos fracos do contexto têm uma tarefa cada (1 base, 2 aviso, 3 acoplamento, 4 diálogos, 5 build).
- **Consistência de nomes:** `set_blank_state`, `resolve_blank_baseline`, `blank_limit_reached` e `ConfirmDialog` aparecem com a mesma assinatura onde são usados.
- **Review Focus:** cada linha tem teste: pasta diferente, config antigo e grafia do caminho (Tarefa 1); intervalo reduzido e intervalo 0 (Tarefas 2 e 3).
- **Proporção:** o plano traz só assinaturas, nomes de teste e valores, sem corpos de função.
