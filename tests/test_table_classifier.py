"""测试表格分类器"""

import pytest
from petro_translator.config import TableConfig
from petro_translator.models import Block, BlockType, TableStrategy
from petro_translator.table.classifier import classify_table


@pytest.fixture
def config():
    return TableConfig()


def _make_table_block(html: str = "", block_id: str = "test") -> Block:
    return Block(
        block_id=block_id,
        page_no=0,
        block_type=BlockType.TABLE,
        source_text="",
        table_html=html,
    )


def test_no_html_returns_image(config):
    block = _make_table_block("")
    assert classify_table(block, config) == TableStrategy.IMAGE


def test_simple_table_returns_rebuild(config):
    html = """
    <table>
        <tr><th>A</th><th>B</th></tr>
        <tr><td>1</td><td>2</td></tr>
    </table>
    """
    block = _make_table_block(html)
    assert classify_table(block, config) == TableStrategy.REBUILD


def test_nested_table_returns_image(config):
    html = """
    <table>
        <tr><td><table><tr><td>nested</td></tr></table></td></tr>
    </table>
    """
    block = _make_table_block(html)
    assert classify_table(block, config) == TableStrategy.IMAGE


def test_large_colspan_returns_image(config):
    html = """
    <table>
        <tr><td colspan="5">Wide</td></tr>
        <tr><td>A</td><td>B</td><td>C</td><td>D</td><td>E</td></tr>
    </table>
    """
    block = _make_table_block(html)
    assert classify_table(block, config) == TableStrategy.IMAGE


def test_too_many_columns_returns_image(config):
    cols = "".join(f"<td>{i}</td>" for i in range(10))
    html = f"<table><tr>{cols}</tr></table>"
    block = _make_table_block(html)
    assert classify_table(block, config) == TableStrategy.IMAGE


def test_too_many_cells_returns_image():
    config = TableConfig(max_cells=5)
    html = """
    <table>
        <tr><td>A</td><td>B</td><td>C</td></tr>
        <tr><td>D</td><td>E</td><td>F</td></tr>
    </table>
    """
    block = _make_table_block(html)
    assert classify_table(block, config) == TableStrategy.IMAGE
