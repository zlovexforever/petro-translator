"""配置管理 — 基于 pydantic-settings + YAML"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import yaml
from pydantic import BaseModel
from pydantic_settings import BaseSettings


class OllamaConfig(BaseModel):
    base_url: str = "http://localhost:11434"
    model: str = "translategemma:27b"
    timeout: int = 600
    temperature: float = 0.1


class TermdbConfig(BaseModel):
    path: str = "/Users/zhenmiao/projects/oilgas-termdb"
    csv_name: str = "data/terms.csv"

    @property
    def csv_path(self) -> Path:
        return Path(self.path) / self.csv_name


class MinerUConfig(BaseModel):
    python_path: str = "/Users/zhenmiao/projects/石油专业翻译/.venv_mineru/bin/python"
    bridge_script: str = "scripts/mineru_bridge.py"


class TranslationConfig(BaseModel):
    context_window_size: int = 5
    max_glossary_terms: int = 80


class TableConfig(BaseModel):
    strategy: str = "mixed"     # mixed | all-image | all-rebuild
    max_columns: int = 8
    max_cells: int = 100
    max_span: int = 2


class ExportConfig(BaseModel):
    body_font: str = "SimSun"
    heading_font: str = "SimHei"
    body_size_pt: int = 12
    heading_sizes_pt: list[int] = [14, 13, 12]
    caption_size_pt: int = 10
    line_spacing: float = 1.5
    first_indent_cm: float = 0.74


class Settings(BaseSettings):
    ollama: OllamaConfig = OllamaConfig()
    termdb: TermdbConfig = TermdbConfig()
    mineru: MinerUConfig = MinerUConfig()
    translation: TranslationConfig = TranslationConfig()
    table: TableConfig = TableConfig()
    export: ExportConfig = ExportConfig()


def load_settings(config_path: Optional[str] = None) -> Settings:
    """加载配置，优先读取 YAML，否则使用默认值"""
    if config_path and Path(config_path).exists():
        with open(config_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return Settings(**data)

    # 尝试项目根目录下的默认配置
    default = Path(__file__).parent.parent.parent / "configs" / "default.yaml"
    if default.exists():
        with open(default, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return Settings(**data)

    return Settings()
