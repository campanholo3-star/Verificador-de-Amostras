"""Lógica de interpretação e avanço de identificadores de amostras (números, letras e texto)."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Literal

SequenceKind = Literal["number", "letters", "prefix_number", "prefix_letters"]
ExtractionMode = Literal["auto", "first_block", "block_n", "after_prefix"]

_DATE_8_RE = re.compile(r"^(?:19|20)\d{6}$")


def letters_to_int(letters: str) -> int:
    """Converte letras estilo coluna Excel (A=1, Z=26, AA=27) para inteiro positivo."""
    cleaned = letters.strip().upper()
    if not cleaned or not cleaned.isalpha():
        raise ValueError(f"Identificador alfabético inválido: {letters!r}")
    value = 0
    for ch in cleaned:
        value = value * 26 + (ord(ch) - ord("A") + 1)
    return value


def int_to_letters(index: int, uppercase: bool = True) -> str:
    """Converte inteiro positivo (1=A, 26=Z, 27=AA) de volta para letras."""
    if index < 1:
        raise ValueError(f"Índice alfabético deve ser >= 1, recebido {index}")
    chars: list[str] = []
    n = index
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(ord("A") + rem))
    result = "".join(reversed(chars))
    return result if uppercase else result.lower()


@dataclass(frozen=True)
class SequenceSpec:
    """Especificação do início e formato de uma sequência de amostras."""

    raw_start: str
    kind: SequenceKind
    prefix: str
    start_index: int
    pad_width: int = 0
    uppercase: bool = True
    step: int = 1
    batch_filter_prefix: str = ""
    end_index: int | None = None

    @property
    def is_letter_based(self) -> bool:
        return self.kind in ("letters", "prefix_letters")

    def format_index(self, index: int) -> str:
        """Formata um índice numérico da sequência conforme o padrão inicial."""
        if self.is_letter_based:
            if index < 1:
                return f"{self.prefix}?"
            token = int_to_letters(index, uppercase=self.uppercase)
            return f"{self.prefix}{token}"
        if self.pad_width > 0 and index >= 0:
            return f"{self.prefix}{index:0{self.pad_width}d}"
        return f"{self.prefix}{index}"

    def next_index(self, index: int) -> int:
        return index + self.step

    def is_in_batch_range(self, index: int) -> bool:
        """Retorna True se o índice é igual ou posterior ao início do lote na direção configurada."""
        if self.step >= 0:
            return index >= self.start_index
        return index <= self.start_index

    def is_after_batch_end(self, index: int) -> bool:
        """Retorna True se houver amostra final configurada e o índice a ultrapassar."""
        if self.end_index is None:
            return False
        if self.step >= 0:
            return index > self.end_index
        return index < self.end_index


def parse_end_index(end_text: str, base_spec: SequenceSpec) -> int | None:
    """Interpreta o campo opcional 'Amostra final' garantindo compatibilidade com o início."""
    raw = end_text.strip()
    if not raw:
        return None
    parsed = parse_sequence_spec(raw, step=base_spec.step, batch_prefix=base_spec.batch_filter_prefix)
    if parsed.is_letter_based != base_spec.is_letter_based or parsed.prefix.lower() != base_spec.prefix.lower():
        raise ValueError(
            f"Amostra inicial ('{base_spec.raw_start}') e final ('{raw}') precisam seguir o mesmo formato."
        )
    if base_spec.step >= 0 and parsed.start_index < base_spec.start_index:
        raise ValueError("Na ordem crescente, a amostra final deve ser maior ou igual à inicial.")
    if base_spec.step < 0 and parsed.start_index > base_spec.start_index:
        raise ValueError("Na ordem decrescente, a amostra final deve ser menor ou igual à inicial.")
    return parsed.start_index


def parse_sequence_spec(
    start_text: str,
    step: int = 1,
    batch_prefix: str = "",
    end_text: str = "",
) -> SequenceSpec:
    """Interpreta o campo 'Início do lote' em números, letras ou texto+sequência."""
    raw = start_text.strip()
    if not raw:
        raise ValueError("Informe a amostra inicial (ex: 1, 001, 1000, A ou Leite_001).")
    if step not in (1, -1):
        raise ValueError("O passo da sequência deve ser +1 ou -1.")

    filter_prefix = batch_prefix.strip()

    # 1) Número puro: "1", "001", "1000"
    if raw.isdigit():
        pad_width = len(raw) if (len(raw) > 1 and raw.startswith("0")) else 0
        spec = SequenceSpec(
            raw_start=raw,
            kind="number",
            prefix="",
            start_index=int(raw),
            pad_width=pad_width,
            step=step,
            batch_filter_prefix=filter_prefix,
        )
    # 2) Letras puras: "A", "B", "AA"
    elif raw.isalpha():
        spec = SequenceSpec(
            raw_start=raw,
            kind="letters",
            prefix="",
            start_index=letters_to_int(raw),
            uppercase=raw.isupper(),
            step=step,
            batch_filter_prefix=filter_prefix,
        )
    # 3) Prefixo + número no final: "Soja_001", "Leite-10", "A234"
    elif (m_num := re.match(r"^(.*?)(\d+)$", raw)) is not None:
        inferred_prefix, digits = m_num.group(1), m_num.group(2)
        pad_width = len(digits) if (len(digits) > 1 and digits.startswith("0")) else 0
        effective_filter = filter_prefix or inferred_prefix
        spec = SequenceSpec(
            raw_start=raw,
            kind="prefix_number",
            prefix=inferred_prefix,
            start_index=int(digits),
            pad_width=pad_width,
            step=step,
            batch_filter_prefix=effective_filter,
        )
    # 4) Prefixo com separador + letras no final: "Lote_A", "Soja-B", "Amostra AA"
    elif (m_let := re.match(r"^(.*?[_\-\s])([A-Za-z]+)$", raw)) is not None:
        inferred_prefix, letters = m_let.group(1), m_let.group(2)
        effective_filter = filter_prefix or inferred_prefix
        spec = SequenceSpec(
            raw_start=raw,
            kind="prefix_letters",
            prefix=inferred_prefix,
            start_index=letters_to_int(letters),
            uppercase=letters.isupper(),
            step=step,
            batch_filter_prefix=effective_filter,
        )
    else:
        raise ValueError(
            f"Formato de amostra inicial não reconhecido: {start_text!r}. "
            "Use número (ex: 1000), letra (ex: A) ou prefixo+sequência (ex: Leite_001)."
        )

    if end_text.strip():
        end_idx = parse_end_index(end_text, spec)
        return SequenceSpec(
            raw_start=spec.raw_start,
            kind=spec.kind,
            prefix=spec.prefix,
            start_index=spec.start_index,
            pad_width=spec.pad_width,
            uppercase=spec.uppercase,
            step=spec.step,
            batch_filter_prefix=spec.batch_filter_prefix,
            end_index=end_idx,
        )
    return spec


@dataclass(frozen=True)
class ExtractedSample:
    """Resultado da extração de um identificador de amostra a partir do nome do arquivo."""

    index: int
    raw_token: str
    display_id: str
    has_batch_prefix: bool = True


def _split_blocks(stem: str) -> list[str]:
    return [blk for blk in re.split(r"[_\-\s\.]+", stem.strip()) if blk]


def _extract_number_from_token(token: str) -> int | None:
    if token.isdigit():
        return int(token)
    m = re.search(r"(\d+)", token)
    if m:
        return int(m.group(1))
    return None


def _extract_letters_from_token(token: str) -> str | None:
    if token.isalpha():
        return token
    m = re.match(r"^([A-Za-z]+)", token)
    if m:
        return m.group(1)
    return None


def _matches_prefix_in_stem(stem: str, prefix: str) -> bool:
    if not prefix:
        return True
    return prefix.lower() in stem.lower()


def extract_sample_id(
    stem: str,
    spec: SequenceSpec,
    mode: ExtractionMode = "auto",
    block_index: int = 1,
) -> ExtractedSample | None:
    """Extrai o identificador da amostra a partir do nome base (sem extensão) do arquivo."""
    clean_stem = stem.strip()
    if not clean_stem:
        return None

    filter_prefix = spec.batch_filter_prefix
    has_prefix = _matches_prefix_in_stem(clean_stem, filter_prefix)

    # Modo após prefixo explícito (ou prefixo extraído do início do lote)
    if mode == "after_prefix" or (mode == "auto" and spec.prefix):
        target_prefix = filter_prefix or spec.prefix
        if target_prefix:
            if spec.is_letter_based:
                pattern = re.compile(
                    re.escape(target_prefix) + r"([A-Za-z]+)(?=$|[_\-\s\.0-9])",
                    re.IGNORECASE,
                )
                m = pattern.search(clean_stem)
                if m:
                    raw_tok = m.group(1)
                    idx = letters_to_int(raw_tok)
                    return ExtractedSample(
                        index=idx,
                        raw_token=raw_tok,
                        display_id=spec.format_index(idx),
                        has_batch_prefix=True,
                    )
            else:
                pattern = re.compile(
                    re.escape(target_prefix) + r"(\d+)",
                    re.IGNORECASE,
                )
                m = pattern.search(clean_stem)
                if m:
                    raw_tok = m.group(1)
                    idx = int(raw_tok)
                    return ExtractedSample(
                        index=idx,
                        raw_token=raw_tok,
                        display_id=spec.format_index(idx),
                        has_batch_prefix=True,
                    )
            if mode == "after_prefix":
                return None

    blocks = _split_blocks(clean_stem)
    if not blocks:
        return None

    if mode == "first_block":
        target_blocks = [blocks[0]]
    elif mode == "block_n":
        pos = max(1, block_index) - 1
        if pos >= len(blocks):
            return None
        target_blocks = [blocks[pos]]
    else:
        target_blocks = blocks

    if spec.is_letter_based:
        alpha_blocks = [blk for blk in target_blocks if blk.isalpha()]
        if alpha_blocks:
            # Em modo auto sem prefixo, prioriza blocos curtos (ex: "A", "AB") sobre palavras longas (ex: "Soja")
            max_code_len = max(2, len(spec.raw_start))
            short_alpha = [blk for blk in alpha_blocks if len(blk) <= max_code_len]
            chosen = short_alpha[0] if (mode == "auto" and short_alpha) else alpha_blocks[0]
            idx = letters_to_int(chosen)
            return ExtractedSample(
                index=idx,
                raw_token=chosen,
                display_id=spec.format_index(idx),
                has_batch_prefix=has_prefix,
            )
        if mode in ("first_block", "block_n"):
            cand = _extract_letters_from_token(target_blocks[0])
            if cand:
                idx = letters_to_int(cand)
                return ExtractedSample(
                    index=idx,
                    raw_token=cand,
                    display_id=spec.format_index(idx),
                    has_batch_prefix=has_prefix,
                )
        return None

    # Em modo auto, se o 1º bloco começar com dígitos (ex: "1296Leite_16scans_113104"),
    # prioriza esses dígitos iniciais antes de timestamps posteriores como "113104"
    if mode == "auto" and blocks:
        m_lead = re.match(r"^(\d+)(?:[A-Za-z].*)?$", blocks[0])
        if m_lead and not _DATE_8_RE.match(m_lead.group(1)):
            raw_tok = m_lead.group(1)
            idx = int(raw_tok)
            return ExtractedSample(
                index=idx,
                raw_token=raw_tok,
                display_id=spec.format_index(idx),
                has_batch_prefix=has_prefix,
            )

    # Sequência numérica: prioriza blocos puramente numéricos que não pareçam datas YYYYMMDD
    pure_digits = [blk for blk in target_blocks if blk.isdigit()]
    non_date_digits = [blk for blk in pure_digits if not _DATE_8_RE.match(blk)]
    chosen_digits = non_date_digits or pure_digits

    if chosen_digits:
        raw_tok = chosen_digits[0]
        idx = int(raw_tok)
        return ExtractedSample(
            index=idx,
            raw_token=raw_tok,
            display_id=spec.format_index(idx),
            has_batch_prefix=has_prefix,
        )

    # Fallback: primeiro número dentro do bloco alvo (ex: "S001_NIR1" -> 1)
    for blk in target_blocks:
        val = _extract_number_from_token(blk)
        if val is not None:
            m = re.search(r"(\d+)", blk)
            raw_tok = m.group(1) if m else str(val)
            return ExtractedSample(
                index=val,
                raw_token=raw_tok,
                display_id=spec.format_index(val),
                has_batch_prefix=has_prefix,
            )

    return None


def extract_free_sample_id(
    stem: str,
    mode: ExtractionMode = "auto",
    batch_prefix: str = "",
) -> tuple[str, bool] | None:
    """Extrai o código da amostra em modo livre/aleatório (números, letras ou texto)."""
    clean_stem = stem.strip()
    if not clean_stem:
        return None
    blocks = _split_blocks(clean_stem)
    if not blocks:
        return None

    has_prefix = _matches_prefix_in_stem(clean_stem, batch_prefix.strip())

    if mode == "first_block":
        return (blocks[0], has_prefix)

    # Modo automático: se o 1º bloco começar com dígitos (e não for data YYYYMMDD), extrai os dígitos;
    # caso contrário, usa o 1º bloco alfanumérico (pulando eventual data YYYYMMDD na frente).
    m_lead = re.match(r"^(\d+)(?:[A-Za-z].*)?$", blocks[0])
    if m_lead and not _DATE_8_RE.match(m_lead.group(1)):
        return (m_lead.group(1), has_prefix)

    if not _DATE_8_RE.match(blocks[0]):
        return (blocks[0], has_prefix)

    if len(blocks) > 1:
        return (blocks[1], has_prefix)
    return (blocks[0], has_prefix)
