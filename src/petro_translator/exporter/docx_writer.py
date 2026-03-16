"""DOCX 导出器 — 高质量中文 Word 文档输出

相比 oilgas-translator 的改进:
- 仅在一级标题前插入分页（不再每页强制分页）
- 图片按实际尺寸等比缩放
- 简单表格用 document.add_table() 重建
- 表格标题置于表格上方（中文规范）
- 跟踪编号列表序号
"""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt
from loguru import logger
from PIL import Image

from petro_translator.config import ExportConfig
from petro_translator.models import Block, BlockType, TableStrategy
from petro_translator.exporter.table_builder import build_table


def export_docx(
    blocks: list[Block],
    output_path: str,
    config: ExportConfig,
    title: str = "",
) -> Path:
    """将翻译后的 blocks 导出为 DOCX 文件

    Returns:
        输出文件路径
    """
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    document = Document()
    _init_styles(document, config)

    if title:
        heading = document.add_heading(title, level=1)
        heading.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # 按 (page_no, reading_order) 排序
    sorted_blocks = sorted(blocks, key=lambda b: (b.page_no, b.reading_order))

    # 页面最大宽度（英寸），用于图片缩放
    section = document.sections[0]
    page_width_inches = (
        section.page_width.inches
        - section.left_margin.inches
        - section.right_margin.inches
    )

    index = 0
    while index < len(sorted_blocks):
        block = sorted_blocks[index]
        text = (block.translated_text or block.source_text or "").strip()

        # 跳过空块和页眉页脚
        if block.block_type in {BlockType.HEADER, BlockType.FOOTER}:
            index += 1
            continue

        if not text and not block.image_path:
            index += 1
            continue

        # ── 标题 ──
        if block.block_type == BlockType.TITLE:
            level = min(max(block.heading_level or 1, 1), 3)
            # 一级标题前插入分页（非首个标题）
            if level == 1 and index > 0:
                document.add_page_break()
            paragraph = document.add_paragraph(text, style=f"Heading {level}")
            paragraph.paragraph_format.first_line_indent = None
            index += 1
            continue

        # ── 段落 ──
        if block.block_type == BlockType.PARAGRAPH:
            paragraph = document.add_paragraph(text, style="Normal")
            _format_body(paragraph, config)
            index += 1
            continue

        # ── 列表 ──
        if block.block_type == BlockType.LIST_ITEM:
            style_name = _list_style_name(block)
            cleaned = _strip_list_marker(text)
            paragraph = document.add_paragraph(cleaned, style=style_name)
            paragraph.paragraph_format.first_line_indent = None
            paragraph.paragraph_format.space_after = Pt(3)
            index += 1
            continue

        # ── 表格标题（置于表格上方）──
        if block.block_type == BlockType.TABLE_CAPTION:
            _add_caption(document, text)
            index += 1
            continue

        # ── 表格 ──
        if block.block_type == BlockType.TABLE:
            # 先查看前方是否有表格标题
            next_block = sorted_blocks[index + 1] if index + 1 < len(sorted_blocks) else None

            # 如果下一个 block 是 TABLE_CAPTION，先输出它（中文规范：表标题在上）
            if next_block and next_block.block_type == BlockType.TABLE_CAPTION:
                cap_text = (next_block.translated_text or next_block.source_text or "").strip()
                if cap_text:
                    _add_caption(document, cap_text)
                # 跳过 caption block
                extra_skip = 1
            else:
                extra_skip = 0

            if block.table_strategy == TableStrategy.REBUILD and block.table_data_translated:
                build_table(
                    document,
                    block.table_data_translated,
                    header_row=True,
                    font_name_east_asia=config.body_font,
                    font_size_pt=config.caption_size_pt,
                )
            elif block.image_path and Path(block.image_path).exists():
                _add_image(document, block.image_path, page_width_inches)
            elif text:
                paragraph = document.add_paragraph(text, style="Normal")
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER

            index += 1 + extra_skip
            continue

        # ── 图片 ──
        if block.block_type == BlockType.FIGURE:
            if block.image_path and Path(block.image_path).exists():
                _add_image(document, block.image_path, page_width_inches)
            # 检查下一个 block 是否为图注
            next_block = sorted_blocks[index + 1] if index + 1 < len(sorted_blocks) else None
            if next_block and next_block.block_type == BlockType.FIGURE_CAPTION:
                cap_text = (next_block.translated_text or next_block.source_text or "").strip()
                if cap_text:
                    _add_caption(document, cap_text)
                index += 2
                continue
            index += 1
            continue

        # ── 图注（无前导图片时独立出现）──
        if block.block_type == BlockType.FIGURE_CAPTION:
            _add_caption(document, text)
            index += 1
            continue

        # ── 公式 ──
        if block.block_type == BlockType.FORMULA:
            if block.image_path and Path(block.image_path).exists():
                _add_image(document, block.image_path, page_width_inches)
            elif text:
                paragraph = document.add_paragraph(text, style="Normal")
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            index += 1
            continue

        # ── 其他（fallback）──
        if text:
            paragraph = document.add_paragraph(text, style="Normal")
            _format_body(paragraph, config)
        index += 1

    document.save(str(output))
    logger.info(f"DOCX exported: {output}")
    return output


# ── 样式初始化 ────────────────────────────────────────────────────────────────

def _init_styles(document: Document, config: ExportConfig) -> None:
    """初始化文档样式"""
    style_fonts = {
        "Normal": config.body_font,
        "Heading 1": config.heading_font,
        "Heading 2": config.heading_font,
        "Heading 3": config.heading_font,
        "Caption": config.body_font,
    }
    for style_name, east_asia_font in style_fonts.items():
        style = document.styles[style_name]
        style.font.name = "Times New Roman"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), east_asia_font)

    # Normal 样式
    normal = document.styles["Normal"]
    normal.font.size = Pt(config.body_size_pt)
    nf = normal.paragraph_format
    nf.first_line_indent = Cm(config.first_indent_cm)
    nf.space_before = Pt(0)
    nf.space_after = Pt(6)
    nf.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE

    # 标题样式
    for i, style_name in enumerate(["Heading 1", "Heading 2", "Heading 3"]):
        style = document.styles[style_name]
        size = config.heading_sizes_pt[i] if i < len(config.heading_sizes_pt) else 12
        style.font.size = Pt(size)
        hf = style.paragraph_format
        hf.space_before = Pt(12)
        hf.space_after = Pt(6)
        hf.line_spacing_rule = WD_LINE_SPACING.SINGLE

    # Caption 样式
    caption = document.styles["Caption"]
    caption.font.size = Pt(config.caption_size_pt)
    cf = caption.paragraph_format
    cf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cf.space_before = Pt(3)
    cf.space_after = Pt(6)
    cf.line_spacing_rule = WD_LINE_SPACING.SINGLE


# ── 辅助函数 ──────────────────────────────────────────────────────────────────

def _format_body(paragraph, config: ExportConfig) -> None:
    pf = paragraph.paragraph_format
    pf.first_line_indent = Cm(config.first_indent_cm)
    pf.space_before = Pt(0)
    pf.space_after = Pt(6)
    pf.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE


def _add_caption(document: Document, text: str) -> None:
    if not text:
        return
    paragraph = document.add_paragraph(text, style="Caption")
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER


def _add_image(document: Document, image_path: str, max_width_inches: float) -> None:
    """添加图片，按实际尺寸等比缩放"""
    try:
        with Image.open(image_path) as img:
            w_px, h_px = img.size
            dpi = img.info.get("dpi", (96, 96))
            dpi_x = dpi[0] if isinstance(dpi, tuple) else dpi
            if dpi_x <= 0:
                dpi_x = 96

            w_inches = w_px / dpi_x
            if w_inches > max_width_inches:
                w_inches = max_width_inches

        document.add_picture(image_path, width=Inches(w_inches))
        document.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    except Exception as e:
        logger.warning(f"Failed to add image {image_path}: {e}")
        paragraph = document.add_paragraph(f"[Image: {Path(image_path).name}]")
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER


def _list_style_name(block: Block) -> str:
    if block.list_kind == "number":
        return "List Number"
    if block.list_kind == "bullet":
        return "List Bullet"
    text = (block.translated_text or block.source_text or "").strip()
    if re.match(r"^(\(?\d+[.)]|[A-Za-z][.)])\s+", text):
        return "List Number"
    return "List Bullet"


def _strip_list_marker(text: str) -> str:
    return re.sub(r"^(?:[-*•◦▪]+|\(?\d+[.)]|[A-Za-z][.)])\s*", "", text).strip()
