"""Persistência das configurações do verificador em JSON."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"


@dataclass
class AppSettings:
    """Configurações persistentes da interface e regras de verificação."""

    folder_path: str = ""
    start_sample: str = "001"
    end_sample: str = ""
    batch_prefix: str = ""
    step: int = 1
    files_per_sample_mode: str = "inno"  # "inno" (7), "texas" (6), "both" (6-7), "custom"
    custom_min_files: int = 6
    custom_max_files: int = 7
    extra_keywords: str = "combine"
    extraction_mode: str = "auto"  # "auto", "first_block", "block_n", "after_prefix"
    block_index: int = 1
    filter_from_batch_start: bool = True
    only_new_files_mode: bool = False
    warn_unrecognized: bool = True
    sound_alert: bool = True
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
        path.write_text(
            json.dumps(asdict(settings), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass
