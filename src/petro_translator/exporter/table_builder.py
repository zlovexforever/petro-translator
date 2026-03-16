"""Word 表格构建器 — 从 list[list[str]] 生成 python-docx Table"""

from __future__ import annotations

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.table import Table


def build_table(
    document: Document,
    data: list[list[str]],
    header_row: bool = True,
    font_name_east_asia: str = "SimSun",
    font_size_pt: int = 10,
) -> Table:
    """在 document 中创建表格

    Args:
        document: python-docx Document
        data: 二维字符串数组，data[0] 为表头行
        header_row: 是否将首行格式化为表头
        font_name_east_asia: 中文字体
        font_size_pt: 字体大小

    Returns:
        创建的 Table 对象
    """
    if not data:
        return document.add_table(rows=0, cols=0)

    num_rows = len(data)
    num_cols = max(len(row) for row in data) if data else 0

    table = document.add_table(rows=num_rows, cols=num_cols)
    table.style = "Table Grid"

    for row_idx, row_data in enumerate(data):
        row = table.rows[row_idx]
        for col_idx, cell_text in enumerate(row_data):
            if col_idx >= num_cols:
                break
            cell = row.cells[col_idx]
            cell.text = cell_text

            # 设置字体
            for paragraph in cell.paragraphs:
                for run in paragraph.runs:
                    run.font.size = Pt(font_size_pt)
                    run.font.name = "Times New Roman"
                    run._element.rPr.rFonts.set(qn("w:eastAsia"), font_name_east_asia)

                    # 表头加粗
                    if header_row and row_idx == 0:
                        run.font.bold = True

        # 表头行灰色底色
        if header_row and row_idx == 0:
            _set_row_shading(row, "D9D9D9")

    return table


def _set_row_shading(row, color_hex: str) -> None:
    """设置行底色"""
    for cell in row.cells:
        tc_pr = cell._element.get_or_add_tcPr()
        shading = tc_pr.makeelement(
            qn("w:shd"),
            {
                qn("w:val"): "clear",
                qn("w:color"): "auto",
                qn("w:fill"): color_hex,
            },
        )
        tc_pr.append(shading)
