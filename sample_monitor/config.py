"""Persistência das configurações do verificador em JSON."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import sys
from typing import Any


def get_resource_path(relative_name: str) -> Path:
    """Resolve caminho de recursos embutidos (PyInstaller _MEIPASS ou raiz do projeto)."""
    meipass = getattr(sys, "_MEIPASS", None)
    base = Path(meipass) if meipass else Path(__file__).resolve().parent.parent
    return base / relative_name


def _resolve_default_config_path() -> Path:
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidate = exe_dir / "config.json"
        if os.access(exe_dir, os.W_OK):
            return candidate
        appdata = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(appdata) / "VerificadorDeAmostras" / "config.json"
    return Path(__file__).resolve().parent.parent / "config.json"


DEFAULT_CONFIG_PATH = _resolve_default_config_path()


@dataclass
class AppSettings:
    """Configurações persistentes da interface e regras de verificação."""

    folder_path: str = ""
    verification_mode: str = "sequential"  # "sequential" ou "automatic"
    start_sample: str = "001"
    end_sample: str = ""
    batch_prefix: str = ""
    step: int = 1
    files_per_sample_mode: str = "inno"  # "inno" (7), "texas" (6), "both" (6-7), "custom"
    custom_min_files: int = 6
    custom_max_files: int = 7
    extra_keywords: str = "combine"
    extraction_mode: str = "auto"  # "auto" ou "first_block"
    block_index: int = 1
    filter_from_batch_start: bool = True
    only_new_files_mode: bool = False
    warn_unrecognized: bool = True
    sound_alert: bool = True
    blank_interval_samples: int = 15
    blank_baseline_completed: int = 0
    blank_baseline_folder: str = ""
    floating_x: int | None = None
    floating_y: int | None = None

    def resolve_file_bounds(self) -> tuple[int, int]:
        if self.files_per_sample_mode in ("texas", "spectra", "6"):
            return (6, 6)
        if self.files_per_sample_mode in ("inno", "7"):
            return (7, 7)
        if self.files_per_sample_mode in ("both", "6-7"):
            return (6, 7)
        low = max(1, int(self.custom_min_files))
        high = max(low, int(self.custom_max_files))
        return (low, high)

    def resolve_extra_keywords(self) -> tuple[str, ...]:
        items = [part.strip() for part in self.extra_keywords.split(",") if part.strip()]
        if not items:
            return ("combine",)
        return tuple(items)


def compute_blank_progress(
    completed_samples: int,
    interval: int,
    baseline_completed: int,
) -> tuple[int, int, int]:
    """Retorna (lidas_desde_branco, faltantes_para_branco, baseline_ajustada)."""
    if interval <= 0:
        return (0, 0, max(0, min(baseline_completed, completed_samples)))
    effective_baseline = max(0, min(baseline_completed, completed_samples))
    since_blank = max(0, completed_samples - effective_baseline)
    remaining = max(0, interval - since_blank)
    return (since_blank, remaining, effective_baseline)


def blank_limit_reached(interval: int, remaining: int, already_alerted: bool) -> bool:
    """True uma única vez quando o Branco chega ao limite (e só se o Branco estiver ativo)."""
    return interval > 0 and remaining <= 0 and not already_alerted


def _normalize_folder(folder: str) -> str:
    return os.path.normcase(os.path.normpath(folder.strip()))


def resolve_blank_baseline(saved_baseline: int, saved_folder: str, current_folder: str) -> int:
    """Devolve a base do Branco salva só se ela pertence à mesma pasta; caso contrário, 0."""
    if saved_baseline < 0 or not saved_folder.strip() or not current_folder.strip():
        return 0
    if _normalize_folder(saved_folder) != _normalize_folder(current_folder):
        return 0
    return saved_baseline


def load_settings(path: Path = DEFAULT_CONFIG_PATH) -> AppSettings:
    """Carrega configurações de disco, retornando padrões se não existir ou estiver inválido."""
    if not path.exists():
        return AppSettings()
    try:
        raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return AppSettings()

    defaults = asdict(AppSettings())
    filtered = {key: raw.get(key, val) for key, val in defaults.items()}
    return AppSettings(**filtered)


def save_settings(settings: AppSettings, path: Path = DEFAULT_CONFIG_PATH) -> None:
    """Salva configurações no arquivo JSON."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(asdict(settings), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass
