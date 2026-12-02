# Verificador e Contador de Amostras Espectrais

Aplicativo Desktop Windows para acompanhar em tempo real a sequência de amostras (Soja, Leite, Silagem) salvas pelos equipamentos espectrais em pastas com arquivos Excel/CSV (`.xlsx`, `.xls`, `.xlsm`, `.csv`).

## Como usar neste PC ou em outros PCs (via Google Drive)

Esta pasta é **portátil** — você pode copiá-la para o Google Drive e baixá-la em qualquer outro notebook Windows:

1. **Requisito único no PC**: ter o **Python 3.10+** instalado (não precisa instalar bibliotecas extras).
2. **Atalho com ícone**:
   - Nesta pasta já existe o atalho **`Verificador de Amostras.lnk`** com o ícone **`verificador.ico`** anexado — você pode arrastá-lo ou copiá-lo para a Área de Trabalho neste PC.
   - Em outro PC (após baixar do Google Drive), dê um duplo clique em **`Criar_Atalho_Area_de_Trabalho.bat`** para atualizar automaticamente o atalho com o ícone na pasta e na Área de Trabalho daquele computador.

## Operação no dia a dia

1. Abra pelo atalho ou por **`Iniciar_Verificador.bat`**.
2. Clique em **Procurar...** e selecione a pasta onde os arquivos dos sensores são salvos.
3. Configure **Amostra inicial** (aceita números como `1000` ou `001`, letras como `A`, ou texto+sequência como `Leite_001`) e, se desejar auditar um lote fechado com **Verificar Agora**, preencha também **Amostra final (opc.)**.
   - Opcionalmente informe um **Prefixo / texto** (ex.: `leite`, `Soja_`) para filtrar o lote atual de outros arquivos na mesma pasta.
4. Escolha o **Modelo do sensor** (**Inno (7)** para 3 CSV + 3 DAT + 1 média, **Texas (6)**, **6 a 7** ou **Outro**).
5. Em **Alertar extras**, mantenha `combine` para detectar automaticamente arquivos `combine` / `combined` (a quantidade encontrada é exibida na caixa flutuante e no painel).
6. Ligue o botão animado **ON / OFF**:
   - Uma caixa flutuante retangular horizontal aparecerá sempre visível na tela (pode ser arrastada para qualquer posição).
   - **Verde**: sequência correta (mostra amostra **ANTERIOR** e **ATUAL**).
   - **Vermelho + tremor**: indica repetição, quebra de sequência, amostra incompleta ou arquivo `combine` / extra detectado.
7. Use o botão **Reset** (com confirmação **Sim / Não**) sempre que iniciar um novo lote/rodada.

## Executar testes

```bash
python -m unittest discover -s tests -v
```
