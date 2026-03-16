#!/usr/bin/env python3
"""Inbox 监控守护进程

定时扫描 data/inbox/，发现新 PDF 文件自动翻译，处理过的跳过。
状态记录在 data/.processed.json，进程日志写入 data/watch.log。

用法:
    python scripts/watch_inbox.py [--interval 60] [--inbox data/inbox] [--output data/output]
"""

import argparse
import json
import os
import signal
import sys
import time
from pathlib import Path

# 项目根目录
ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "src"))


def setup_logging(log_file: str) -> None:
    from loguru import logger
    logger.remove()
    # 同时输出到 stderr 和文件
    logger.add(sys.stderr, level="INFO",
               format="<green>{time:HH:mm:ss}</green> | <level>{level: <7}</level> | <level>{message}</level>")
    logger.add(log_file, level="INFO", rotation="10 MB", retention="30 days",
               format="{time:YYYY-MM-DD HH:mm:ss} | {level: <7} | {message}")


def load_processed(state_file: Path) -> set[str]:
    if state_file.exists():
        with open(state_file) as f:
            return set(json.load(f))
    return set()


def save_processed(state_file: Path, processed: set[str]) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    with open(state_file, "w") as f:
        json.dump(sorted(processed), f, indent=2)


def run_watcher(inbox_dir: Path, output_dir: Path, interval: int, state_file: Path) -> None:
    from loguru import logger
    from petro_translator.config import load_settings
    from petro_translator.pipeline import translate_pdf

    settings = load_settings(str(ROOT / "configs" / "default.yaml"))
    processed = load_processed(state_file)

    logger.info(f"Watcher started: inbox={inbox_dir}, interval={interval}s")
    logger.info(f"Already processed: {len(processed)} files")

    # 优雅退出
    running = True
    def _stop(sig, frame):
        nonlocal running
        logger.info(f"Signal {sig} received, stopping watcher...")
        running = False
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    while running:
        pdfs = sorted(inbox_dir.glob("*.pdf"))
        new_pdfs = [p for p in pdfs if p.name not in processed]

        if new_pdfs:
            logger.info(f"Found {len(new_pdfs)} new PDF(s): {[p.name for p in new_pdfs]}")

        for pdf in new_pdfs:
            if not running:
                break
            logger.info(f"Processing: {pdf.name}")
            try:
                docx = translate_pdf(
                    pdf_path=str(pdf),
                    output_dir=str(output_dir),
                    settings=settings,
                )
                logger.info(f"Done: {pdf.name} -> {Path(docx).name}")
                processed.add(pdf.name)
                save_processed(state_file, processed)
            except Exception as e:
                logger.error(f"Failed: {pdf.name}: {e}")
                # 失败的文件也标记，避免反复重试崩溃
                # 如需重试，手动从 .processed.json 删除对应条目
                processed.add(f"FAILED:{pdf.name}")
                save_processed(state_file, processed)

        # 等待下一次扫描
        for _ in range(interval):
            if not running:
                break
            time.sleep(1)

    logger.info("Watcher stopped.")


def main():
    parser = argparse.ArgumentParser(description="Inbox 监控守护进程")
    parser.add_argument("--interval", type=int, default=60, help="扫描间隔（秒），默认 60")
    parser.add_argument("--inbox", default="data/inbox", help="监控目录")
    parser.add_argument("--output", default="data/output", help="输出目录")
    args = parser.parse_args()

    inbox_dir = ROOT / args.inbox
    output_dir = ROOT / args.output
    state_file = ROOT / "data" / ".processed.json"
    log_file = str(ROOT / "data" / "watch.log")

    inbox_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    setup_logging(log_file)
    run_watcher(inbox_dir, output_dir, args.interval, state_file)


if __name__ == "__main__":
    main()
