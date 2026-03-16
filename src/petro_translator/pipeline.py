"""主编排管线 — 串联解析→后处理→表格分类→术语→翻译→导出"""

from __future__ import annotations

from pathlib import Path

from loguru import logger

from petro_translator.config import Settings
from petro_translator.glossary import GlossaryStore
from petro_translator.models import Block, save_blocks, load_blocks
from petro_translator.parser.mineru import run_mineru, content_list_to_blocks
from petro_translator.parser.postprocess import postprocess_blocks
from petro_translator.table.classifier import classify_tables
from petro_translator.translator import Translator
from petro_translator.exporter.docx_writer import export_docx


def translate_pdf(
    pdf_path: str,
    output_dir: str,
    settings: Settings,
    resume_from: str | None = None,
) -> Path:
    """翻译单个 PDF 文件

    Args:
        pdf_path: PDF 文件路径
        output_dir: 输出目录
        settings: 配置
        resume_from: 从哪个 checkpoint 恢复 ("parsed" / "translated")

    Returns:
        输出 DOCX 文件路径
    """
    pdf = Path(pdf_path)
    if not pdf.exists():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    stem = pdf.stem
    work_dir = out_dir / f"{stem}_work"
    work_dir.mkdir(exist_ok=True)

    parsed_checkpoint = work_dir / f"{stem}_parsed.json"
    translated_checkpoint = work_dir / f"{stem}_translated.json"
    output_docx = out_dir / f"{stem}_translated.docx"

    # ── Step 1: 解析 ──
    if resume_from == "translated" and translated_checkpoint.exists():
        logger.info(f"Resuming from translated checkpoint: {translated_checkpoint}")
        blocks = load_blocks(str(translated_checkpoint))
    elif resume_from == "parsed" and parsed_checkpoint.exists():
        logger.info(f"Resuming from parsed checkpoint: {parsed_checkpoint}")
        blocks = load_blocks(str(parsed_checkpoint))
    else:
        logger.info(f"=== Step 1/5: MinerU 解析 ===")
        mineru_result = run_mineru(
            pdf_path=str(pdf),
            output_dir=str(work_dir),
            settings=settings,
        )
        content_list = mineru_result.get("content_list", [])
        image_dir = mineru_result.get("image_dir", str(work_dir / "images"))

        blocks = content_list_to_blocks(content_list, image_dir)
        logger.info(f"Parsed {len(blocks)} blocks from {len(content_list)} items")

        # ── Step 2: 后处理 ──
        logger.info(f"=== Step 2/5: 后处理 ===")
        blocks = postprocess_blocks(blocks, pdf_path=str(pdf))

        # ── Step 3: 表格分类 ──
        logger.info(f"=== Step 3/5: 表格分类 ===")
        blocks = classify_tables(blocks, settings.table)

        # 保存解析 checkpoint
        save_blocks(blocks, str(parsed_checkpoint))
        logger.info(f"Parsed checkpoint saved: {parsed_checkpoint}")

    # ── Step 4: 术语加载 + 翻译 ──
    if resume_from != "translated":
        logger.info(f"=== Step 4/5: 翻译 ===")

        # 加载术语库
        glossary = GlossaryStore(settings.termdb.csv_path)

        # 翻译
        translator = Translator(settings, glossary)
        if not translator.is_available:
            raise RuntimeError(
                "Ollama service not available. "
                "Please start Ollama and ensure the translation model is loaded."
            )

        blocks = translator.translate_blocks(blocks)

        # 保存翻译 checkpoint
        save_blocks(blocks, str(translated_checkpoint))
        logger.info(f"Translated checkpoint saved: {translated_checkpoint}")

    # ── Step 5: DOCX 导出 ──
    logger.info(f"=== Step 5/5: DOCX 导出 ===")
    docx_path = export_docx(
        blocks=blocks,
        output_path=str(output_docx),
        config=settings.export,
        title=stem,
    )

    logger.info(f"Pipeline complete: {docx_path}")
    return docx_path
