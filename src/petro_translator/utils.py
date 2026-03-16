"""通用工具 — 日志配置、ID 生成"""

import sys
import uuid

from loguru import logger


def setup_logging(level: str = "INFO") -> None:
    """配置 loguru 日志"""
    logger.remove()
    logger.add(
        sys.stderr,
        level=level.upper(),
        format=(
            "<green>{time:HH:mm:ss}</green> | "
            "<level>{level: <7}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan> | "
            "<level>{message}</level>"
        ),
    )


def gen_block_id(page_no: int, index: int) -> str:
    """生成 block ID: p{page}_{index}"""
    return f"p{page_no}_{index:03d}"


def gen_uuid() -> str:
    """生成短 UUID（8 字符）"""
    return uuid.uuid4().hex[:8]
