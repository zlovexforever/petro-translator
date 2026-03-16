"""HTML 表格解析 — 将 HTML <table> 转换为 list[list[str]]"""

from __future__ import annotations

from bs4 import BeautifulSoup


def parse_html_table(html: str) -> list[list[str]]:
    """将 HTML table 解析为二维字符串数组

    处理 colspan/rowspan 展开：被合并的单元格复制内容到展开位置。

    Args:
        html: 包含 <table> 的 HTML 字符串

    Returns:
        list[list[str]] — 每行每列的文本内容

    Raises:
        ValueError: HTML 中无 <table> 标签
    """
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if not table:
        raise ValueError("No <table> found in HTML")

    rows = table.find_all("tr")
    if not rows:
        return []

    # 第一遍：确定表格维度
    max_cols = 0
    for row in rows:
        cols_in_row = 0
        for cell in row.find_all(["td", "th"]):
            colspan = int(cell.get("colspan", 1))
            cols_in_row += colspan
        max_cols = max(max_cols, cols_in_row)

    num_rows = len(rows)

    # 初始化网格
    grid: list[list[str | None]] = [[None] * max_cols for _ in range(num_rows)]

    # 第二遍：填充网格（处理 colspan/rowspan）
    for row_idx, row in enumerate(rows):
        col_idx = 0
        for cell in row.find_all(["td", "th"]):
            # 找到当前行第一个空位
            while col_idx < max_cols and grid[row_idx][col_idx] is not None:
                col_idx += 1
            if col_idx >= max_cols:
                break

            text = cell.get_text(strip=True)
            colspan = int(cell.get("colspan", 1))
            rowspan = int(cell.get("rowspan", 1))

            # 填充 rowspan × colspan 区域
            for dr in range(rowspan):
                for dc in range(colspan):
                    r = row_idx + dr
                    c = col_idx + dc
                    if r < num_rows and c < max_cols and grid[r][c] is None:
                        grid[r][c] = text

            col_idx += colspan

    # 将 None 替换为空字符串
    result: list[list[str]] = []
    for row in grid:
        result.append([cell if cell is not None else "" for cell in row])

    return result
