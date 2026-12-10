# Verificador e Contador de Amostras Espectrais

Aplicativo Desktop Windows para acompanhar em tempo real a sequência de amostras (Soja, Leite, Silagem) salvas pelos equipamentos espectrais em pastas com arquivos Excel/CSV (`.xlsx`, `.xls`, `.xlsm`, `.csv`).

## Instalação rápida em outros computadores (sem precisar de Python)

1. Baixe a pasta (via **GitHub** `Code -> Download ZIP` ou **Google Drive**).
2. Para **instalar com atalhos automáticos** (Área de Trabalho e Menu Iniciar), dê um duplo clique em **`Instalar_Verificador.bat`**.
3. Ou, se preferir rodar direto de forma portátil sem instalar, dê um duplo clique em **`Verificador de Amostras.exe`**.

*(Caso queira rodar diretamente pelo código-fonte Python 3.10+, use **`Iniciar_Verificador.bat`** ou **`Criar_Atalho_Area_de_Trabalho.bat`**.)*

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

## Gerar o executável

Dê dois cliques em `Gerar_Executavel.bat` (ou rode-o no terminal). Ele usa o PyInstaller
(`pip install pyinstaller`), gera `dist\Verificador de Amostras.exe` e copia o arquivo para a raiz do projeto.
