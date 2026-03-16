"""术语库封装 — 从 oilgas-termdb 加载术语，匹配当前文本"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from loguru import logger


class GlossaryStore:
    """封装 oilgas-termdb 的 TermStore，提供翻译所需的术语接口"""

    def __init__(self, termdb_csv_path: str | Path) -> None:
        self._store = None
        self._csv_path = Path(termdb_csv_path)

        if not self._csv_path.exists():
            logger.warning(f"Termdb CSV not found: {self._csv_path}")
            return

        try:
            from termdb.store import TermStore
            self._store = TermStore(self._csv_path, auto_backup=False)
            stats = self._store.stats
            logger.info(
                f"Glossary loaded: {stats['active']} active terms "
                f"from {self._csv_path.name}"
            )
        except ImportError:
            logger.warning(
                "termdb package not installed. "
                "Run: pip install -e /Users/zhenmiao/projects/oilgas-termdb"
            )
        except Exception as e:
            logger.warning(f"Failed to load termdb: {e}")

    @property
    def available(self) -> bool:
        return self._store is not None

    def get_relevant_terms(self, text: str) -> dict[str, str]:
        """返回文本中出现的术语映射 {en_term: zh_term}"""
        if not self._store:
            return {}

        entries = self._store.get_relevant_terms(text)
        result: dict[str, str] = {}
        for entry in entries:
            if entry.zh_term:
                result[entry.en_term] = entry.zh_term
            elif entry.keep_original:
                result[entry.en_term] = entry.en_term  # 禁译词
        return result

    def get_forbidden_terms(self, text: str) -> list[str]:
        """返回文本中出现的禁译词列表"""
        if not self._store:
            return []

        entries = self._store.get_relevant_terms(text)
        return [e.en_term for e in entries if e.keep_original]

    def format_glossary_constraint(
        self,
        terms: dict[str, str],
        forbidden: Optional[list[str]] = None,
        max_terms: int = 80,
    ) -> str:
        """格式化术语约束为 prompt 文本"""
        lines: list[str] = []

        if terms:
            term_items = sorted(terms.items())
            if len(term_items) > max_terms:
                term_items = term_items[:max_terms]

            lines.append("## 术语约束（翻译时必须使用以下对应词）")
            lines.append("")
            lines.append("| English Term | 中文翻译 |")
            lines.append("|---|---|")
            for src, tgt in term_items:
                lines.append(f"| {src} | {tgt} |")
            lines.append("")

        if forbidden:
            lines.append("## 禁译词（以下词语必须保留英文原文）")
            lines.append("")
            for term in sorted(forbidden):
                lines.append(f"- **{term}**")
            lines.append("")

        return "\n".join(lines) if lines else ""

    def format_context_paragraphs(
        self,
        recent_sources: list[str],
        recent_translations: list[str],
        max_pairs: int = 3,
    ) -> str:
        """格式化前文上下文"""
        if not recent_sources or not recent_translations:
            return "（无前文上下文）"

        pairs = list(zip(recent_sources, recent_translations))[-max_pairs:]
        lines: list[str] = []
        for i, (src, tgt) in enumerate(pairs, 1):
            src_d = src[:200] + "..." if len(src) > 200 else src
            tgt_d = tgt[:200] + "..." if len(tgt) > 200 else tgt
            lines.append(f"**前文 {i} 原文**: {src_d}")
            lines.append(f"**前文 {i} 译文**: {tgt_d}")
            lines.append("")
        return "\n".join(lines)
