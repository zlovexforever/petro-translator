"""测试后处理模块"""

from petro_translator.models import Block, BlockType
from petro_translator.parser.postprocess import (
    fix_reading_order,
    merge_split_paragraphs,
)


def _block(block_id: str, page: int, y0: float, x0: float, **kw) -> Block:
    return Block(
        block_id=block_id,
        page_no=page,
        block_type=kw.get("block_type", BlockType.PARAGRAPH),
        source_text=kw.get("text", f"Text {block_id}"),
        bbox=(x0, y0, x0 + 100, y0 + 20),
    )


def test_reading_order_by_position():
    """blocks 应按 (page, y0, x0) 排序"""
    blocks = [
        _block("b3", 0, 100, 0),
        _block("b1", 0, 10, 0),
        _block("b2", 0, 50, 0),
    ]
    result = fix_reading_order(blocks)
    assert [b.block_id for b in result] == ["b1", "b2", "b3"]
    assert [b.reading_order for b in result] == [0, 1, 2]


def test_reading_order_multi_page():
    blocks = [
        _block("p1_b", 1, 10, 0),
        _block("p0_b", 0, 50, 0),
        _block("p0_a", 0, 10, 0),
    ]
    result = fix_reading_order(blocks)
    assert [b.block_id for b in result] == ["p0_a", "p0_b", "p1_b"]


def test_merge_adjacent_paragraphs():
    """不以句末标点结尾的相邻段落应合并"""
    blocks = [
        Block(
            block_id="a", page_no=0, block_type=BlockType.PARAGRAPH,
            source_text="The reservoir has",
            bbox=(0, 0, 200, 20),
        ),
        Block(
            block_id="b", page_no=0, block_type=BlockType.PARAGRAPH,
            source_text="high permeability values.",
            bbox=(0, 22, 200, 42),
        ),
    ]
    result = merge_split_paragraphs(blocks)
    assert len(result) == 1
    assert "reservoir has high permeability" in result[0].source_text


def test_no_merge_after_period():
    """以句号结尾的段落不合并"""
    blocks = [
        Block(
            block_id="a", page_no=0, block_type=BlockType.PARAGRAPH,
            source_text="First paragraph.",
            bbox=(0, 0, 200, 20),
        ),
        Block(
            block_id="b", page_no=0, block_type=BlockType.PARAGRAPH,
            source_text="Second paragraph.",
            bbox=(0, 22, 200, 42),
        ),
    ]
    result = merge_split_paragraphs(blocks)
    assert len(result) == 2


def test_no_merge_different_types():
    """不同类型的 block 不合并"""
    blocks = [
        Block(
            block_id="a", page_no=0, block_type=BlockType.PARAGRAPH,
            source_text="Some text",
            bbox=(0, 0, 200, 20),
        ),
        Block(
            block_id="b", page_no=0, block_type=BlockType.TITLE,
            source_text="A Title",
            bbox=(0, 22, 200, 42),
        ),
    ]
    result = merge_split_paragraphs(blocks)
    assert len(result) == 2
