"""解析后处理 — reading order 修正、段落合并、内容完整性校验"""

from __future__ import annotations

from loguru import logger

from petro_translator.models import Block, BlockType


def postprocess_blocks(
    blocks: list[Block],
    pdf_path: str | None = None,
    loss_threshold: float = 0.15,
) -> list[Block]:
    """执行全部后处理步骤

    1. 按 (page_no, bbox_y0, bbox_x0) 重排 reading order
    2. 合并被 MinerU 拆散的相邻段落
    3. 内容完整性校验（与 pdfminer 全文对比）

    Returns:
        处理后的 blocks 列表
    """
    blocks = fix_reading_order(blocks)
    blocks = merge_split_paragraphs(blocks)

    if pdf_path:
        check_content_completeness(blocks, pdf_path, loss_threshold)

    return blocks


def fix_reading_order(blocks: list[Block]) -> list[Block]:
    """按 (page_no, bbox_y0, bbox_x0) 重排 blocks，修正 reading order

    对于有 bbox 的 blocks，按页内位置排序。
    对于无 bbox 的 blocks，保持原有相对顺序。
    """
    # 按页分组
    pages: dict[int, list[Block]] = {}
    for b in blocks:
        pages.setdefault(b.page_no, []).append(b)

    result: list[Block] = []
    for page_no in sorted(pages.keys()):
        page_blocks = pages[page_no]

        # 分为有 bbox 和无 bbox 两组
        with_bbox = [b for b in page_blocks if b.bbox]
        without_bbox = [b for b in page_blocks if not b.bbox]

        # 有 bbox 的按 (y0, x0) 排序
        with_bbox.sort(key=lambda b: (b.bbox[1], b.bbox[0]))

        # 合并：有 bbox 的优先，无 bbox 的追加在末尾
        merged = with_bbox + without_bbox

        # 更新 reading_order
        for order, b in enumerate(merged):
            b.reading_order = order

        result.extend(merged)

    logger.debug(f"Reading order fixed: {len(result)} blocks across {len(pages)} pages")
    return result


def merge_split_paragraphs(blocks: list[Block]) -> list[Block]:
    """合并被 MinerU 拆散的段落

    条件：
    - 连续两个 PARAGRAPH 块
    - 同页
    - 有 bbox 且垂直距离 < 行高的 1.5 倍
    - 前一段不以句末标点结尾
    """
    if not blocks:
        return blocks

    merged: list[Block] = [blocks[0]]

    for b in blocks[1:]:
        prev = merged[-1]

        if (
            prev.block_type == BlockType.PARAGRAPH
            and b.block_type == BlockType.PARAGRAPH
            and prev.page_no == b.page_no
            and _should_merge(prev, b)
        ):
            # 合并文本
            prev.source_text = prev.source_text.rstrip() + " " + b.source_text.lstrip()
            # 扩展 bbox
            if prev.bbox and b.bbox:
                prev.bbox = (
                    min(prev.bbox[0], b.bbox[0]),
                    min(prev.bbox[1], b.bbox[1]),
                    max(prev.bbox[2], b.bbox[2]),
                    max(prev.bbox[3], b.bbox[3]),
                )
            logger.debug(f"Merged block {b.block_id} into {prev.block_id}")
        else:
            merged.append(b)

    if len(merged) < len(blocks):
        logger.info(f"Merged {len(blocks) - len(merged)} split paragraphs")

    return merged


def _should_merge(prev: Block, curr: Block) -> bool:
    """判断两个段落是否应合并"""
    # 前一段以句末标点结尾 → 不合并
    text = prev.source_text.rstrip()
    if text and text[-1] in ".!?。！？":
        return False

    # 检查 bbox 垂直距离
    if prev.bbox and curr.bbox:
        prev_height = prev.bbox[3] - prev.bbox[1]
        if prev_height <= 0:
            return False
        gap = curr.bbox[1] - prev.bbox[3]
        # 间距 > 1.5 倍行高 → 不合并
        if gap > prev_height * 1.5:
            return False
        # 间距 < 0（重叠）→ 不合并
        if gap < -prev_height * 0.5:
            return False
        return True

    # 无 bbox 信息时不合并
    return False


def check_content_completeness(
    blocks: list[Block],
    pdf_path: str,
    loss_threshold: float = 0.15,
) -> float:
    """用 pdfminer.six 提取全文，与 MinerU 输出对比，检查丢失率

    Returns:
        丢失率 (0.0 ~ 1.0)
    """
    try:
        from pdfminer.high_level import extract_text
    except ImportError:
        logger.warning("pdfminer.six not installed, skipping completeness check")
        return 0.0

    try:
        pdfminer_text = extract_text(pdf_path)
    except Exception as e:
        logger.warning(f"pdfminer extraction failed: {e}")
        return 0.0

    # 归一化：去空白、转小写
    def normalize(text: str) -> set[str]:
        words = text.lower().split()
        return {w.strip(".,;:!?()[]{}\"'") for w in words if len(w) > 2}

    pdfminer_words = normalize(pdfminer_text)
    if not pdfminer_words:
        return 0.0

    mineru_text = " ".join(b.source_text for b in blocks if b.source_text)
    mineru_words = normalize(mineru_text)

    # 丢失率 = pdfminer 中有但 MinerU 中没有的词 / pdfminer 总词数
    missing = pdfminer_words - mineru_words
    loss_rate = len(missing) / len(pdfminer_words)

    if loss_rate > loss_threshold:
        logger.warning(
            f"Content loss rate {loss_rate:.1%} exceeds threshold {loss_threshold:.0%}. "
            f"MinerU may have missed {len(missing)} words."
        )
    else:
        logger.info(f"Content completeness check passed: loss rate {loss_rate:.1%}")

    return loss_rate
