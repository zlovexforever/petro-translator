"""MinerU 解析器 — 通过 subprocess 调用 mineru_bridge.py"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from loguru import logger

from petro_translator.config import Settings
from petro_translator.models import Block, BlockType
from petro_translator.utils import gen_block_id


# content_list type → BlockType 映射
_TYPE_MAP = {
    "text": BlockType.PARAGRAPH,
    "title": BlockType.TITLE,
    "table": BlockType.TABLE,
    "table_caption": BlockType.TABLE_CAPTION,
    "image": BlockType.FIGURE,
    "figure_caption": BlockType.FIGURE_CAPTION,
    "equation": BlockType.FORMULA,
    "list": BlockType.LIST_ITEM,
    "header": BlockType.HEADER,
    "footer": BlockType.FOOTER,
}

# _layout_type → BlockType 覆盖映射
_LAYOUT_TYPE_MAP = {
    "title": BlockType.TITLE,
    "text": BlockType.PARAGRAPH,
    "list": BlockType.LIST_ITEM,
    "image": BlockType.FIGURE,
    "table": BlockType.TABLE,
    "index": None,  # 目录索引块 → 丢弃
}


def run_mineru(pdf_path: str, output_dir: str, settings: Settings) -> dict:
    """调用 MinerU bridge 脚本解析 PDF

    Returns:
        解析结果字典，包含 content_list, image_dir 等
    """
    bridge_script = Path(__file__).parent.parent.parent.parent / settings.mineru.bridge_script
    python_path = settings.mineru.python_path

    if not bridge_script.exists():
        raise FileNotFoundError(f"MinerU bridge script not found: {bridge_script}")

    cmd = [python_path, str(bridge_script), pdf_path, output_dir]
    logger.info(f"Running MinerU: {' '.join(cmd)}")

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=1200,  # 20 分钟超时
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("MinerU parsing timed out (>20min)")
    except FileNotFoundError:
        raise RuntimeError(
            f"MinerU Python not found: {python_path}. "
            "Please ensure the MinerU virtual environment is set up."
        )

    if result.returncode != 0:
        stderr = result.stderr[:500] if result.stderr else "(no stderr)"
        raise RuntimeError(f"MinerU failed (rc={result.returncode}): {stderr}")

    # 解析 stdout 的 JSON 摘要
    try:
        summary = json.loads(result.stdout.strip().split("\n")[-1])
    except (json.JSONDecodeError, IndexError):
        raise RuntimeError(f"Cannot parse MinerU output: {result.stdout[:200]}")

    if summary.get("status") != "ok":
        raise RuntimeError(f"MinerU error: {summary.get('error', 'unknown')}")

    # 读取完整结果文件
    output_file = summary["output_file"]
    with open(output_file, "r", encoding="utf-8") as f:
        full_result = json.load(f)

    logger.info(
        f"MinerU completed: {summary.get('content_count', 0)} items, "
        f"{summary.get('elapsed_seconds', 0)}s, mode={summary.get('classify', '?')}"
    )
    return full_result


def _resolve_image_path(image_dir: str, img_name: str) -> str:
    """解析图片路径

    MinerU 的 img_path 形如 "images/filename.jpg"，
    而 image_dir 已经是 ".../images/"，直接拼接会变成双层 images/images/。
    解决：先尝试 image_dir/img_name（去掉重复的 images/ 前缀），再 fallback 到父目录拼接。
    """
    image_dir_path = Path(image_dir)
    img_dir_name = image_dir_path.name  # e.g. "images"

    # 如果 img_name 以 image_dir 目录名开头，说明 MinerU 已包含该前缀
    parts = Path(img_name).parts
    if parts and parts[0] == img_dir_name:
        # 用父目录拼接（剥掉重复前缀）
        return str(image_dir_path.parent / img_name)

    # 否则直接拼接
    return str(image_dir_path / img_name)


def content_list_to_blocks(content_list: list[dict], image_dir: str) -> list[Block]:
    """将 MinerU content_list 转换为 Block 列表

    使用 _layout_type（bbox IoU 匹配注入）优化类型判定。
    丢弃 _layout_type="index" 的噪声块。
    """
    blocks: list[Block] = []
    page_counters: dict[int, int] = {}

    for item in content_list:
        page_no = item.get("page_idx", 0)
        layout_type = item.get("_layout_type")

        # 丢弃目录索引块
        if layout_type == "index":
            continue

        # 确定 block_type: 优先用 _layout_type，否则用 content_list 原始 type
        raw_type = item.get("type", "text")
        if layout_type and layout_type in _LAYOUT_TYPE_MAP:
            mapped = _LAYOUT_TYPE_MAP[layout_type]
            if mapped is None:
                continue
            block_type = mapped
        else:
            block_type = _TYPE_MAP.get(raw_type, BlockType.PARAGRAPH)

        # 生成 block ID
        idx = page_counters.get(page_no, 0)
        page_counters[page_no] = idx + 1
        block_id = gen_block_id(page_no, idx)

        # 提取文本
        source_text = item.get("text", "").strip()

        # 提取 bbox
        bbox = None
        if item.get("_layout_bbox"):
            bbox = tuple(item["_layout_bbox"][:4])
        elif item.get("bbox"):
            bbox = tuple(item["bbox"][:4])

        # reading order (从 para_blocks 序号)
        reading_order = item.get("_para_order", idx)

        # 构建 Block
        block = Block(
            block_id=block_id,
            page_no=page_no,
            block_type=block_type,
            source_text=source_text,
            bbox=bbox,
            reading_order=reading_order,
        )

        # 表格特殊处理
        if block_type == BlockType.TABLE:
            block.table_html = item.get("table_body", item.get("html", ""))
            # 表格图片路径
            img_name = item.get("img_path", "")
            if img_name:
                block.image_path = _resolve_image_path(image_dir, img_name)

        # 图片路径
        if block_type == BlockType.FIGURE:
            img_name = item.get("img_path", "")
            if img_name:
                block.image_path = _resolve_image_path(image_dir, img_name)

        # 标题级别
        if block_type == BlockType.TITLE:
            block.heading_level = _detect_heading_level(source_text)

        # 列表类型
        if block_type == BlockType.LIST_ITEM:
            block.list_kind = _detect_list_kind(source_text)

        blocks.append(block)

    return blocks


def _detect_heading_level(text: str) -> int:
    """根据文本模式猜测标题层级"""
    import re
    text = text.strip()
    # "1." / "1 " 开头 → H1
    if re.match(r"^\d+[\.\s]", text):
        # "1.1" → H2, "1.1.1" → H3
        m = re.match(r"^(\d+(?:\.\d+)*)", text)
        if m:
            parts = m.group(1).split(".")
            return min(len(parts), 3)
    # "Chapter" / "CHAPTER" → H1
    if re.match(r"^(?:chapter|CHAPTER)\b", text, re.IGNORECASE):
        return 1
    return 1  # 默认 H1


def _detect_list_kind(text: str) -> str:
    """检测列表类型"""
    import re
    text = text.strip()
    if re.match(r"^(\(?\d+[.)]|[A-Za-z][.)])\s+", text):
        return "number"
    return "bullet"
