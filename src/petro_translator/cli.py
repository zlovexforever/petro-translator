"""CLI 接口 — typer 命令行"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from loguru import logger

from petro_translator.config import load_settings
from petro_translator.utils import setup_logging

app = typer.Typer(
    name="petro-translate",
    help="石油技术文档 PDF→中文Word 翻译工具",
)


@app.command()
def file(
    pdf_path: str = typer.Argument(..., help="输入 PDF 文件路径"),
    output_dir: str = typer.Option("data/output", "-o", "--output", help="输出目录"),
    config: Optional[str] = typer.Option(None, "--config", help="配置文件路径"),
    termdb: Optional[str] = typer.Option(None, "--termdb", help="termdb 路径"),
    ollama_url: Optional[str] = typer.Option(None, "--ollama-url", help="Ollama URL"),
    model: Optional[str] = typer.Option(None, "--model", help="模型名称"),
    table_strategy: Optional[str] = typer.Option(
        None, "--table-strategy", help="表格策略: mixed|all-image|all-rebuild"
    ),
    resume_from: Optional[str] = typer.Option(
        None, "--resume", help="从 checkpoint 恢复: parsed|translated"
    ),
    log_level: str = typer.Option("INFO", "--log-level", help="日志级别"),
):
    """翻译单个 PDF 文件"""
    setup_logging(log_level)

    settings = load_settings(config)

    # 覆盖配置
    if termdb:
        settings.termdb.path = termdb
    if ollama_url:
        settings.ollama.base_url = ollama_url
    if model:
        settings.ollama.model = model
    if table_strategy:
        settings.table.strategy = table_strategy

    from petro_translator.pipeline import translate_pdf

    try:
        docx_path = translate_pdf(
            pdf_path=pdf_path,
            output_dir=output_dir,
            settings=settings,
            resume_from=resume_from,
        )
        typer.echo(f"\n翻译完成: {docx_path}")
    except Exception as e:
        logger.error(f"翻译失败: {e}")
        raise typer.Exit(code=1)


@app.command()
def batch(
    input_dir: str = typer.Argument(..., help="输入目录（包含 PDF 文件）"),
    output_dir: str = typer.Option("data/output", "-o", "--output", help="输出目录"),
    config: Optional[str] = typer.Option(None, "--config", help="配置文件路径"),
    termdb: Optional[str] = typer.Option(None, "--termdb", help="termdb 路径"),
    ollama_url: Optional[str] = typer.Option(None, "--ollama-url", help="Ollama URL"),
    model: Optional[str] = typer.Option(None, "--model", help="模型名称"),
    table_strategy: Optional[str] = typer.Option(
        None, "--table-strategy", help="表格策略: mixed|all-image|all-rebuild"
    ),
    log_level: str = typer.Option("INFO", "--log-level", help="日志级别"),
):
    """批量翻译目录中的所有 PDF 文件"""
    setup_logging(log_level)

    settings = load_settings(config)

    if termdb:
        settings.termdb.path = termdb
    if ollama_url:
        settings.ollama.base_url = ollama_url
    if model:
        settings.ollama.model = model
    if table_strategy:
        settings.table.strategy = table_strategy

    from petro_translator.pipeline import translate_pdf

    input_path = Path(input_dir)
    if not input_path.is_dir():
        typer.echo(f"Error: {input_dir} is not a directory", err=True)
        raise typer.Exit(code=1)

    pdfs = sorted(input_path.glob("*.pdf"))
    if not pdfs:
        typer.echo(f"No PDF files found in {input_dir}")
        raise typer.Exit(code=0)

    typer.echo(f"Found {len(pdfs)} PDF files")

    success = 0
    failed = 0
    for i, pdf in enumerate(pdfs, 1):
        typer.echo(f"\n{'='*60}")
        typer.echo(f"[{i}/{len(pdfs)}] {pdf.name}")
        typer.echo(f"{'='*60}")

        try:
            translate_pdf(
                pdf_path=str(pdf),
                output_dir=output_dir,
                settings=settings,
            )
            success += 1
        except Exception as e:
            logger.error(f"Failed: {pdf.name}: {e}")
            failed += 1

    typer.echo(f"\nBatch complete: {success} success, {failed} failed")


if __name__ == "__main__":
    app()
