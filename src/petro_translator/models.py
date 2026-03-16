"""数据模型 — Block, Document 及相关枚举"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Optional


class BlockType(str, Enum):
    TITLE = "title"
    PARAGRAPH = "paragraph"
    TABLE = "table"
    TABLE_CAPTION = "table_caption"
    FIGURE = "figure"
    FIGURE_CAPTION = "figure_caption"
    FORMULA = "formula"
    LIST_ITEM = "list_item"
    HEADER = "header"
    FOOTER = "footer"


class TableStrategy(str, Enum):
    REBUILD = "rebuild"   # 简单表格 → Word 真实表格
    IMAGE = "image"       # 复杂表格 → 保留原图


# 不翻译的块类型
SKIP_BLOCK_TYPES = {
    BlockType.FIGURE,
    BlockType.FORMULA,
    BlockType.HEADER,
    BlockType.FOOTER,
}


@dataclass
class Block:
    block_id: str
    page_no: int
    block_type: BlockType
    source_text: str
    translated_text: str = ""
    bbox: Optional[tuple[float, float, float, float]] = None
    reading_order: int = 0

    # 表格相关
    table_html: str = ""
    table_strategy: Optional[TableStrategy] = None
    table_data: Optional[list[list[str]]] = None
    table_data_translated: Optional[list[list[str]]] = None

    # 图片相关
    image_path: str = ""

    # 标题/列表相关
    heading_level: int = 0
    list_kind: str = ""  # "number" / "bullet" / ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["block_type"] = self.block_type.value
        if self.table_strategy:
            d["table_strategy"] = self.table_strategy.value
        if self.bbox:
            d["bbox"] = list(self.bbox)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> Block:
        d = d.copy()
        d["block_type"] = BlockType(d["block_type"])
        if d.get("table_strategy"):
            d["table_strategy"] = TableStrategy(d["table_strategy"])
        if d.get("bbox"):
            d["bbox"] = tuple(d["bbox"])
        return cls(**d)


def save_blocks(blocks: list[Block], path: str) -> None:
    """将 blocks 保存为 JSON checkpoint"""
    data = [b.to_dict() for b in blocks]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_blocks(path: str) -> list[Block]:
    """从 JSON checkpoint 加载 blocks"""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return [Block.from_dict(d) for d in data]
