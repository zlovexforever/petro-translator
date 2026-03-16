"""表格策略分类器 — 简单表格 REBUILD vs 复杂表格 IMAGE"""

from __future__ import annotations

from loguru import logger

from petro_translator.config import TableConfig
from petro_translator.models import Block, BlockType, TableStrategy
from petro_translator.table.html_to_data import parse_html_table


def classify_table(block: Block, config: TableConfig) -> TableStrategy:
    """判定单个表格 block 的处理策略

    简单表格条件（全部满足）:
    - 有可解析的 HTML
    - 列数 ≤ max_columns
    - 无 rowspan/colspan > max_span
    - 总单元格 < max_cells
    - 无嵌套表格

    任一不满足 → IMAGE
    """
    html = block.table_html
    if not html:
        logger.debug(f"Table {block.block_id}: no HTML → IMAGE")
        return TableStrategy.IMAGE

    # 检查嵌套表格
    if html.lower().count("<table") > 1:
        logger.debug(f"Table {block.block_id}: nested tables → IMAGE")
        return TableStrategy.IMAGE

    # 检查大 colspan/rowspan
    import re
    for attr in ("colspan", "rowspan"):
        spans = re.findall(rf'{attr}\s*=\s*["\']?(\d+)', html, re.IGNORECASE)
        for s in spans:
            if int(s) > config.max_span:
                logger.debug(f"Table {block.block_id}: {attr}={s} > {config.max_span} → IMAGE")
                return TableStrategy.IMAGE

    # 尝试解析 HTML
    try:
        data = parse_html_table(html)
    except Exception as e:
        logger.debug(f"Table {block.block_id}: parse failed ({e}) → IMAGE")
        return TableStrategy.IMAGE

    if not data:
        return TableStrategy.IMAGE

    # 检查列数
    max_cols = max(len(row) for row in data)
    if max_cols > config.max_columns:
        logger.debug(f"Table {block.block_id}: {max_cols} cols > {config.max_columns} → IMAGE")
        return TableStrategy.IMAGE

    # 检查总单元格数
    total_cells = sum(len(row) for row in data)
    if total_cells > config.max_cells:
        logger.debug(f"Table {block.block_id}: {total_cells} cells > {config.max_cells} → IMAGE")
        return TableStrategy.IMAGE

    logger.debug(
        f"Table {block.block_id}: {len(data)} rows × {max_cols} cols → REBUILD"
    )
    return TableStrategy.REBUILD


def classify_tables(blocks: list[Block], config: TableConfig) -> list[Block]:
    """为所有 TABLE 类型 blocks 标记策略

    根据 config.strategy:
    - "mixed": 逐表判定
    - "all-image": 全部 IMAGE
    - "all-rebuild": 全部 REBUILD
    """
    for block in blocks:
        if block.block_type != BlockType.TABLE:
            continue

        if config.strategy == "all-image":
            block.table_strategy = TableStrategy.IMAGE
        elif config.strategy == "all-rebuild":
            block.table_strategy = TableStrategy.REBUILD
            if block.table_html:
                try:
                    block.table_data = parse_html_table(block.table_html)
                except Exception:
                    block.table_strategy = TableStrategy.IMAGE
        else:
            # mixed — 逐表判定
            block.table_strategy = classify_table(block, config)
            if block.table_strategy == TableStrategy.REBUILD and block.table_html:
                try:
                    block.table_data = parse_html_table(block.table_html)
                except Exception:
                    block.table_strategy = TableStrategy.IMAGE

    rebuild_count = sum(
        1 for b in blocks
        if b.block_type == BlockType.TABLE and b.table_strategy == TableStrategy.REBUILD
    )
    image_count = sum(
        1 for b in blocks
        if b.block_type == BlockType.TABLE and b.table_strategy == TableStrategy.IMAGE
    )
    logger.info(f"Table classification: {rebuild_count} REBUILD, {image_count} IMAGE")

    return blocks
