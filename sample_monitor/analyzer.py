"""Analisador de pasta de amostras espectrais (sequência, repetição, quantidade e arquivo combine)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
import time
from typing import Literal

from .sequence import (
    ExtractionMode,
    SequenceSpec,
    extract_free_sample_id,
    extract_sample_id,
)

SUPPORTED_EXTENSIONS = {".xlsx", ".xls", ".xlsm", ".csv", ".dat"}
IGNORED_EXACT_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}
IGNORED_TEMP_SUFFIXES = (".tmp", ".part", ".crdownload", ".bak")

AlertKind = Literal[
    "combine",
    "repetition",
    "sequence_break",
    "incomplete",
    "unrecognized",
    "folder_error",
]
VerificationMode = Literal["sequential", "automatic"]


@dataclass(frozen=True)
class AnalysisConfig:
    """Parâmetros de verificação da pasta."""

    spec: SequenceSpec | None = None
    sequence_mode: VerificationMode = "sequential"
    batch_prefix: str = ""
    min_files_per_sample: int = 7
    max_files_per_sample: int = 7
    extra_keywords: tuple[str, ...] = ("combine",)
    extraction_mode: ExtractionMode = "auto"
    block_index: int = 1
    filter_from_batch_start: bool = True
    warn_unrecognized: bool = True
    check_batch_end: bool = False
    stale_incomplete_seconds: float | None = None
    reference_time: float | None = None
    ignored_filenames: frozenset[str] = field(default_factory=frozenset)
    corrected_filenames: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class AlertItem:
    """Alerta detectado durante a análise."""

    kind: AlertKind
    title: str
    detail: str
    sample_id: str = ""
    filename: str = ""


@dataclass(frozen=True)
class SampleRecord:
    """Estado consolidado de uma amostra identificada na pasta."""

    index: int
    display_id: str
    files: tuple[str, ...]
    expected_min: int
    expected_max: int
    is_current: bool
    status: Literal["ok", "in_progress", "incomplete", "repeated", "out_of_order"]
    note: str = ""

    @property
    def file_count(self) -> int:
        return len(self.files)


@dataclass(frozen=True)
class AnalysisResult:
    """Resultado completo da verificação da pasta em um instante."""

    folder_exists: bool
    current_sample: str
    previous_sample: str
    current_file_count: int
    expected_min: int
    expected_max: int
    total_samples: int
    total_sample_files: int
    ignored_prior_files: int
    extra_flagged_files: tuple[str, ...]
    unrecognized_files: tuple[str, ...]
    alerts: tuple[AlertItem, ...]
    samples: tuple[SampleRecord, ...]
    all_seen_filenames: frozenset[str]

    @property
    def has_error(self) -> bool:
        return len(self.alerts) > 0

    @property
    def expected_label(self) -> str:
        if self.expected_min == self.expected_max:
            return str(self.expected_max)
        return f"{self.expected_min}-{self.expected_max}"

    @property
    def completed_samples(self) -> int:
        """Total de amostras que atingiram a quantidade esperada de arquivos (mesmo fora de ordem)."""
        return sum(
            1
            for rec in self.samples
            if self.expected_min <= rec.file_count <= self.expected_max
        )

    @property
    def problem_samples(self) -> tuple[SampleRecord, ...]:
        """Amostras com quantidade de arquivos incorreta (incompleta ou excesso/repetida)."""
        return tuple(
            rec for rec in self.samples if rec.status in ("incomplete", "repeated")
        )

    @property
    def current_in_progress_sample(self) -> SampleRecord | None:
        """Retorna a amostra atual se ela ainda estiver incompleta em andamento."""
        for rec in reversed(self.samples):
            if rec.status == "in_progress":
                return rec
        return None

    @property
    def has_in_progress(self) -> bool:
        """Indica se há amostra atual aguardando conclusão de arquivos."""
        return self.current_in_progress_sample is not None


def _is_system_or_temp_file(path: Path) -> bool:
    name_lower = path.name.lower()
    if name_lower in IGNORED_EXACT_NAMES:
        return True
    if name_lower.startswith("~$") or name_lower.startswith("."):
        return True
    if name_lower.endswith(IGNORED_TEMP_SUFFIXES):
        return True
    return False


_AVERAGE_TOKEN_RE = re.compile(r"(?:^|[_\-\s])average(?:[_\-\s.]|$)", re.IGNORECASE)


def _has_average_summary_file(
    files: tuple[str, ...],
    sample_id: str,
    batch_prefix: str,
) -> bool:
    """Detecta arquivo final de média (ex.: *_average.csv no Inno) indicando fim da leitura."""
    if "average" in sample_id.lower() or "average" in batch_prefix.lower():
        return False
    return any(_AVERAGE_TOKEN_RE.search(Path(name).stem) for name in files)


def _matches_extra_keyword(filename: str, keywords: tuple[str, ...]) -> str | None:
    lower_name = filename.lower()
    for kw in keywords:
        cleaned = kw.strip().lower()
        if cleaned and cleaned in lower_name:
            return kw.strip()
    return None


def analyze_folder(folder: Path | str, config: AnalysisConfig) -> AnalysisResult:
    """Analisa todos os arquivos relevantes da pasta e retorna estado + alertas."""
    folder_path = Path(folder)
    if not folder_path.exists() or not folder_path.is_dir():
        return AnalysisResult(
            folder_exists=False,
            current_sample="-",
            previous_sample="-",
            current_file_count=0,
            expected_min=config.min_files_per_sample,
            expected_max=config.max_files_per_sample,
            total_samples=0,
            total_sample_files=0,
            ignored_prior_files=0,
            extra_flagged_files=(),
            unrecognized_files=(),
            alerts=(
                AlertItem(
                    kind="folder_error",
                    title="Pasta inválida",
                    detail=f"A pasta não foi encontrada: {folder_path}",
                ),
            ),
            samples=(),
            all_seen_filenames=frozenset(),
        )

    entries: list[tuple[int, str, Path]] = []
    for item in folder_path.iterdir():
        if not item.is_file():
            continue
        if _is_system_or_temp_file(item):
            continue
        if item.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        try:
            stat = item.stat()
            mtime_ns = stat.st_mtime_ns
        except OSError:
            continue
        entries.append((mtime_ns, item.name.lower(), item))

    # Ordena cronologicamente para detectar repetições fora de ordem e identificar atual/anterior
    entries.sort(key=lambda e: (e[0], e[1]))
    all_seen_filenames = frozenset(item.name for _, _, item in entries)

    alerts: list[AlertItem] = []
    extra_flagged: list[str] = []
    unrecognized: list[str] = []
    ignored_prior = 0

    grouped_files: dict[int, list[str]] = {}
    latest_mtime_by_idx: dict[int, float] = {}
    display_by_index: dict[int, str] = {}
    free_key_to_idx: dict[str, int] = {}
    next_free_idx = 1
    corrected_indices_seen: set[int] = set()
    live_events: list[tuple[int, str, str]] = []
    chronological_distinct: list[int] = []
    reappeared_indices: set[int] = set()
    total_sample_files = 0

    is_automatic = config.sequence_mode == "automatic"
    effective_prefix = config.batch_prefix or (config.spec.batch_filter_prefix if config.spec else "")

    for mtime_ns, _, item in entries:
        if item.name in config.ignored_filenames:
            ignored_prior += 1
            continue

        matched_kw = _matches_extra_keyword(item.name, config.extra_keywords)
        if matched_kw is not None:
            extra_flagged.append(item.name)
            alerts.append(
                AlertItem(
                    kind="combine",
                    title=f"Arquivo extra ({matched_kw})",
                    detail=f"Arquivo indesejado detectado na pasta: {item.name}",
                    filename=item.name,
                )
            )
            continue

        if is_automatic:
            free_res = extract_free_sample_id(
                stem=item.stem,
                mode=config.extraction_mode,
                batch_prefix=effective_prefix,
            )
            if free_res is None:
                unrecognized.append(item.name)
                if config.warn_unrecognized:
                    alerts.append(
                        AlertItem(
                            kind="unrecognized",
                            title="Arquivo não identificado",
                            detail=f"Não foi possível identificar o código da amostra em: {item.name}",
                            filename=item.name,
                        )
                    )
                continue

            free_disp, has_prefix = free_res
            if effective_prefix and not has_prefix:
                if config.filter_from_batch_start:
                    ignored_prior += 1
                    continue
                unrecognized.append(item.name)
                if config.warn_unrecognized:
                    alerts.append(
                        AlertItem(
                            kind="unrecognized",
                            title="Prefixo fora do lote",
                            detail=(
                                f"Arquivo '{item.name}' não contém o prefixo de lote "
                                f"'{effective_prefix}'."
                            ),
                            filename=item.name,
                        )
                    )
                continue

            norm_key = free_disp.lower()
            if norm_key not in free_key_to_idx:
                free_key_to_idx[norm_key] = next_free_idx
                next_free_idx += 1
            idx = free_key_to_idx[norm_key]
            disp_id = free_disp
        else:
            if config.spec is None:
                raise ValueError("Modo sequencial exige especificação de amostra inicial.")
            extracted = extract_sample_id(
                stem=item.stem,
                spec=config.spec,
                mode=config.extraction_mode,
                block_index=config.block_index,
            )

            if extracted is None:
                unrecognized.append(item.name)
                if config.warn_unrecognized:
                    alerts.append(
                        AlertItem(
                            kind="unrecognized",
                            title="Arquivo não identificado",
                            detail=f"Não foi possível identificar o número/código da amostra em: {item.name}",
                            filename=item.name,
                        )
                    )
                continue

            # Se há filtro de prefixo de lote (ex: Leite_001) e o arquivo não pertence a este prefixo,
            # trata como arquivo de outro lote se filtro estiver ativo
            if config.spec.batch_filter_prefix and not extracted.has_batch_prefix:
                if config.filter_from_batch_start:
                    ignored_prior += 1
                    continue
                unrecognized.append(item.name)
                if config.warn_unrecognized:
                    alerts.append(
                        AlertItem(
                            kind="unrecognized",
                            title="Prefixo fora do lote",
                            detail=(
                                f"Arquivo '{item.name}' não contém o prefixo de lote "
                                f"'{config.spec.batch_filter_prefix}'."
                            ),
                            filename=item.name,
                        )
                    )
                continue

            # Verifica se está antes do início do lote
            if not config.spec.is_in_batch_range(extracted.index):
                if config.filter_from_batch_start:
                    ignored_prior += 1
                    continue
                alerts.append(
                    AlertItem(
                        kind="sequence_break",
                        title="Abaixo do início do lote",
                        detail=(
                            f"Amostra {extracted.display_id} está antes do início configurado "
                            f"({config.spec.raw_start})."
                        ),
                        sample_id=extracted.display_id,
                        filename=item.name,
                    )
                )

            # Verifica se ultrapassou a amostra final (quando configurada)
            if config.spec.is_after_batch_end(extracted.index):
                end_label = config.spec.format_index(config.spec.end_index or extracted.index)
                alerts.append(
                    AlertItem(
                        kind="sequence_break",
                        title="Acima da amostra final",
                        detail=(
                            f"Amostra {extracted.display_id} ultrapassa o final configurado "
                            f"({end_label}) no arquivo {item.name}."
                        ),
                        sample_id=extracted.display_id,
                        filename=item.name,
                    )
                )

            idx = extracted.index
            disp_id = extracted.display_id

        total_sample_files += 1
        display_by_index.setdefault(idx, disp_id)
        grouped_files.setdefault(idx, []).append(item.name)
        mtime_sec = mtime_ns / 1_000_000_000.0
        prev_ts = latest_mtime_by_idx.get(idx)
        if prev_ts is None or mtime_sec > prev_ts:
            latest_mtime_by_idx[idx] = mtime_sec

        if item.name in config.corrected_filenames:
            corrected_indices_seen.add(idx)
        else:
            live_events.append((idx, disp_id, item.name))

    # Semeia a ordem corrigida pelos nomes/números para arquivos já consolidados pelo botão Corrigir
    step_dir = 1 if (is_automatic or config.spec is None) else config.spec.step
    if corrected_indices_seen:
        chronological_distinct.extend(
            sorted(corrected_indices_seen, reverse=(step_dir < 0))
        )
    seen_indices: set[int] = set(corrected_indices_seen)

    for idx, disp_id, fname in live_events:
        if not chronological_distinct:
            chronological_distinct.append(idx)
        elif chronological_distinct[-1] != idx:
            if not config.check_batch_end:
                prev_idx = chronological_distinct[-1]
                if idx in seen_indices:
                    reappeared_indices.add(idx)
                    alerts.append(
                        AlertItem(
                            kind="repetition",
                            title="Número repetido fora de ordem",
                            detail=(
                                f"Amostra {disp_id} apareceu novamente ({fname}) "
                                f"depois da amostra {display_by_index[prev_idx]}."
                            ),
                            sample_id=disp_id,
                            filename=fname,
                        )
                    )
                elif not is_automatic and (
                    (step_dir > 0 and idx < prev_idx) or (step_dir < 0 and idx > prev_idx)
                ):
                    reappeared_indices.add(idx)
                    alerts.append(
                        AlertItem(
                            kind="sequence_break",
                            title="Ordem trocada na sequência",
                            detail=(
                                f"Amostra {disp_id} foi salva após {display_by_index[prev_idx]} "
                                f"({fname})."
                            ),
                            sample_id=disp_id,
                            filename=fname,
                        )
                    )
            chronological_distinct.append(idx)
        seen_indices.add(idx)

    # Verifica quebras de sequência na ordem esperada do lote (apenas no modo sequencial)
    sorted_indices = sorted(grouped_files.keys(), reverse=(step_dir < 0))

    # Identifica amostra atual e anterior (ordem da sequência na auditoria; cronológica em tempo real)
    if config.check_batch_end and sorted_indices:
        current_idx = sorted_indices[-1]
        current_sample = display_by_index[current_idx]
        current_file_count = len(grouped_files[current_idx])
        previous_sample = display_by_index[sorted_indices[-2]] if len(sorted_indices) >= 2 else "-"
    elif chronological_distinct:
        current_idx = chronological_distinct[-1]
        current_sample = display_by_index[current_idx]
        current_file_count = len(grouped_files[current_idx])
        if len(chronological_distinct) >= 2:
            prev_idx = chronological_distinct[-2]
            previous_sample = display_by_index[prev_idx]
        else:
            previous_sample = "-"
    else:
        current_idx = None
        current_sample = "-"
        previous_sample = "-"
        current_file_count = 0

    if not is_automatic and config.spec is not None:
        if sorted_indices:
            first_idx = sorted_indices[0]
            if first_idx != config.spec.start_index:
                expected_first = config.spec.format_index(config.spec.start_index)
                found_first = display_by_index[first_idx]
                alerts.append(
                    AlertItem(
                        kind="sequence_break",
                        title="Quebra no início do lote",
                        detail=(
                            f"Esperado iniciar em {expected_first}, mas a primeira amostra "
                            f"encontrada foi {found_first}."
                        ),
                        sample_id=found_first,
                    )
                )

            for pos in range(len(sorted_indices) - 1):
                a = sorted_indices[pos]
                b = sorted_indices[pos + 1]
                expected_next = config.spec.next_index(a)
                if b != expected_next:
                    missing: list[str] = []
                    cursor = expected_next
                    # Lista até 5 faltantes para manter mensagem legível
                    while cursor != b and len(missing) < 5:
                        missing.append(config.spec.format_index(cursor))
                        cursor = config.spec.next_index(cursor)
                    missing_str = ", ".join(missing)
                    if cursor != b:
                        missing_str += ", ..."
                    alerts.append(
                        AlertItem(
                            kind="sequence_break",
                            title="Quebra de sequência",
                            detail=(
                                f"Faltando amostra(s) {missing_str} entre "
                                f"{display_by_index[a]} e {display_by_index[b]}."
                            ),
                            sample_id=display_by_index[b],
                        )
                    )

            # Verifica se faltaram amostras até a amostra final (auditoria completa / Verificar Agora)
            if config.check_batch_end and config.spec.end_index is not None:
                last_idx = sorted_indices[-1]
                if (config.spec.step > 0 and last_idx < config.spec.end_index) or (
                    config.spec.step < 0 and last_idx > config.spec.end_index
                ):
                    missing_end: list[str] = []
                    cursor = config.spec.next_index(last_idx)
                    end_idx = config.spec.end_index
                    while len(missing_end) < 5:
                        missing_end.append(config.spec.format_index(cursor))
                        if cursor == end_idx:
                            break
                        cursor = config.spec.next_index(cursor)
                    missing_end_str = ", ".join(missing_end)
                    if cursor != end_idx:
                        missing_end_str += ", ..."
                    alerts.append(
                        AlertItem(
                            kind="sequence_break",
                            title="Lote incompleto no final",
                            detail=(
                                f"Faltando amostra(s) até {config.spec.format_index(end_idx)}: "
                                f"{missing_end_str}."
                            ),
                            sample_id=config.spec.format_index(end_idx),
                        )
                    )
        elif config.check_batch_end and config.spec.end_index is not None:
            alerts.append(
                AlertItem(
                    kind="sequence_break",
                    title="Lote vazio",
                    detail=(
                        f"Nenhuma amostra encontrada entre {config.spec.raw_start} e "
                        f"{config.spec.format_index(config.spec.end_index)}."
                    ),
                )
            )

    # Verifica quantidade de arquivos por amostra (excesso = repetição; falta em amostra anterior = incompleta)
    sample_records: list[SampleRecord] = []
    for idx in sorted_indices:
        files = tuple(grouped_files[idx])
        disp = display_by_index[idx]
        count = len(files)
        is_current = idx == current_idx

        if count > config.max_files_per_sample:
            status = "repeated"
            note = f"Excesso/Repetição ({count}/{config.max_files_per_sample} arquivos)"
            alerts.append(
                AlertItem(
                    kind="repetition",
                    title="Número repetido (excesso de arquivos)",
                    detail=(
                        f"Amostra {disp} tem {count} arquivos (máximo esperado: "
                        f"{config.max_files_per_sample}). Possível leitura repetida."
                    ),
                    sample_id=disp,
                )
            )
        elif idx in reappeared_indices:
            status = "out_of_order"
            note = "Reapareceu fora de ordem"
        elif count < config.min_files_per_sample:
            stale_expired = False
            if is_current and not config.check_batch_end:
                has_avg_summary = _has_average_summary_file(files, disp, effective_prefix)
                if config.stale_incomplete_seconds is not None:
                    now_ref = config.reference_time if config.reference_time is not None else time.time()
                    latest_ts = latest_mtime_by_idx.get(idx, 0.0)
                    wait_limit = (
                        min(2.0, config.stale_incomplete_seconds)
                        if has_avg_summary
                        else config.stale_incomplete_seconds
                    )
                    if (now_ref - latest_ts) >= wait_limit:
                        stale_expired = True
                elif has_avg_summary:
                    stale_expired = True

            if is_current and not config.check_batch_end and not stale_expired:
                status = "in_progress"
                note = f"Em andamento ({count}/{config.min_files_per_sample})"
            else:
                status = "incomplete"
                note = f"Incompleta ({count}/{config.min_files_per_sample} arquivos)"
                alerts.append(
                    AlertItem(
                        kind="incomplete",
                        title="Amostra incompleta",
                        detail=(
                            f"Amostra {disp} ficou com {count} arquivo(s) "
                            f"(mínimo esperado: {config.min_files_per_sample})."
                        ),
                        sample_id=disp,
                    )
                )
        else:
            status = "ok"
            note = "Completa"

        sample_records.append(
            SampleRecord(
                index=idx,
                display_id=disp,
                files=files,
                expected_min=config.min_files_per_sample,
                expected_max=config.max_files_per_sample,
                is_current=is_current,
                status=status,
                note=note,
            )
        )

    return AnalysisResult(
        folder_exists=True,
        current_sample=current_sample,
        previous_sample=previous_sample,
        current_file_count=current_file_count,
        expected_min=config.min_files_per_sample,
        expected_max=config.max_files_per_sample,
        total_samples=len(sorted_indices),
        total_sample_files=total_sample_files,
        ignored_prior_files=ignored_prior,
        extra_flagged_files=tuple(extra_flagged),
        unrecognized_files=tuple(unrecognized),
        alerts=tuple(alerts),
        samples=tuple(sample_records),
        all_seen_filenames=all_seen_filenames,
    )
