"""翻译器 — Ollama REST API 调用（复用 oilgas-translator 核心逻辑）"""

from __future__ import annotations

import re
from typing import Optional

import requests
from loguru import logger
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)
from tqdm import tqdm

from petro_translator.config import Settings
from petro_translator.glossary import GlossaryStore
from petro_translator.models import Block, BlockType, SKIP_BLOCK_TYPES, TableStrategy


# ── 系统指令 ──────────────────────────────────────────────────────────────────

SYSTEM_INSTRUCTION = """\
你是一名资深的石油天然气行业技术文档翻译专家，拥有20年以上油气勘探开发领域的翻译经验。

## 核心能力
- 精通油藏工程、钻完井、采油工程、地质勘探、油气集输等专业领域术语
- 熟悉 Petrel、Eclipse、CMG、PIPESIM 等行业软件的技术文档风格
- 能够准确处理数学公式、工程单位、图表说明等技术内容

## 翻译原则
### 1. 准确性第一
- 严格按照术语约束表翻译专业术语，不得自行创造术语
- 数字、单位、井名、层位名、坐标等客观数据必须原样保留

### 2. 禁译规则
- 软件名（Petrel, Eclipse, CMG, IMEX 等）保留英文原文
- 公司名（Schlumberger, Halliburton 等）保留英文原文
- 技术缩写（API, SPE, GOR, WOR 等）保留英文原文

### 3. 语言风格
- 使用规范的中文技术写作风格，语句通顺、逻辑清晰
- 长句按中文习惯拆分为短句
- 使用中文标点符号

### 4. 格式保持
- 保留原文的层级结构（标题、段落、列表）
- 图表说明完整翻译，图编号保留

## 输出要求
- 只输出翻译结果，不添加解释或评论
- 不要输出"翻译："等前缀
"""

# ── 翻译 prompt 模板 ──────────────────────────────────────────────────────────

DRAFT_PROMPT_TEMPLATE = """\
请将以下英文油气技术文档段落翻译为中文。

## 翻译要求
1. 严格遵守下方术语约束表
2. 禁译词保留英文原文
3. 数字和单位保持原文不变
4. 使用中文标点符号

{glossary_constraint}

## 上下文（前文翻译参考）
{context_section}

## 当前块要求
{block_instruction}

## 待翻译原文
{source_text}

请直接输出中文翻译，不要重复上方任何说明内容。"""

TABLE_PROMPT_TEMPLATE = """\
请翻译以下表格中的所有文字单元格为中文。

## 规则
- 数字、单位、缩写保持原文
- 空单元格保持为空
- 每个单元格的翻译用 | 分隔
- 每行用换行分隔

{glossary_constraint}

## 表格内容（每行以 | 分隔单元格）
{table_text}

请直接输出翻译后的表格（同样格式），不要添加任何说明。"""


# ── UI 片段检测 ───────────────────────────────────────────────────────────────

_UI_SYMBOL_RE = re.compile(r"[●○×□■▲▼◆◇→←↑↓⊙⊗⊕]")
_PARAM_VALUE_RE = re.compile(
    r"\d[\d.e\-]*\s*(?:1/psi|psi\*F|1/F|psi|MPa|bar|atm|mD|md|cP|degF|degC|°F|°C)\b",
    re.IGNORECASE,
)


def _is_ui_fragment(text: str) -> bool:
    """检测是否为 UI 截图 OCR 内容"""
    if not text:
        return False
    stripped = text.strip()

    if len(stripped) <= 2 and _UI_SYMBOL_RE.search(stripped):
        return True
    if re.fullmatch(r"[\d.,\s]+", stripped):
        return True
    if len(stripped) < 5:
        return False
    if len(_UI_SYMBOL_RE.findall(text)) >= 2:
        return True

    newline_count = text.count("\n")
    if newline_count >= 2 and newline_count / len(text) > 1 / 30:
        return True
    if newline_count >= 2 and _UI_SYMBOL_RE.search(text):
        return True
    if newline_count >= 2 and len(_PARAM_VALUE_RE.findall(text)) >= 2:
        return True
    return False


# ── Prompt echo 清理 ──────────────────────────────────────────────────────────

_ECHO_PATTERNS = [
    re.compile(r"^##\s+章节信息\s*\n(?:[ \t]*-[^\n]*\n)*", re.MULTILINE),
    re.compile(r"^##\s+翻译要求\s*\n(?:.*\n)*?(?=^##|\Z)", re.MULTILINE),
    re.compile(r"^##\s+术语约束[^\n]*\n(?:.*\n)*?(?=^##|\Z)", re.MULTILINE),
    re.compile(r"^##\s+上下文[^\n]*\n(?:.*\n)*?(?=^##|\Z)", re.MULTILINE),
    re.compile(r"^##\s+待翻译原文\s*\n", re.MULTILINE),
    re.compile(r"^请将以下英文[^\n]*\n", re.MULTILINE),
    re.compile(r"^[ \t]*-[ \t]*所属章节：[^\n]*\n?", re.MULTILINE),
    re.compile(r"^[ \t]*-[ \t]*章节摘要：[^\n]*\n?", re.MULTILINE),
]


def _strip_prompt_echo(text: str) -> str:
    """清理模型复制 prompt 结构标题的情况"""
    for pat in _ECHO_PATTERNS:
        text = pat.sub("", text)
    return text.strip()


# ── 块指令 ────────────────────────────────────────────────────────────────────

def _get_block_instruction(block: Block) -> str:
    if block.block_type == BlockType.TITLE:
        return "heading: 短句、准确、保留原编号和层级，不展开解释。"
    if block.block_type == BlockType.PARAGRAPH:
        return "paragraph: 使用专业、自然的中文技术表述。"
    if block.block_type in {BlockType.FIGURE_CAPTION, BlockType.TABLE_CAPTION}:
        return "caption: 简洁准确，保留图表编号，不补充正文。"
    if block.block_type == BlockType.LIST_ITEM:
        return "list_item: 保持列表结构，保留编号或项目符号语义。"
    if block.block_type == BlockType.FORMULA:
        return "equation: 不改公式本体，只翻译变量说明或文字注释。"
    return "按原文准确翻译，不添加解释。"


# ── Translator 类 ─────────────────────────────────────────────────────────────

class Translator:
    """基于 Ollama 的石油文档翻译器"""

    def __init__(self, settings: Settings, glossary: Optional[GlossaryStore] = None):
        self._settings = settings
        self._glossary = glossary
        self._base_url = settings.ollama.base_url
        self._model = settings.ollama.model
        self._total_tokens = 0
        self._available = self._check_connection()

        if self._available:
            logger.info(f"Translator ready: {self._base_url}, model={self._model}")
        else:
            logger.warning(f"Ollama not reachable at {self._base_url}")

    def _check_connection(self) -> bool:
        """检查 Ollama 服务可达性和模型可用性"""
        try:
            resp = requests.get(f"{self._base_url}/api/tags", timeout=5)
            if resp.status_code != 200:
                return False

            model_names = [m["name"] for m in resp.json().get("models", [])]

            if self._model in model_names:
                return True

            # 宽松匹配
            base_name = self._model.split(":")[0]
            for name in model_names:
                if name.split(":")[0] == base_name:
                    logger.info(f"Model fuzzy matched: {self._model} → {name}")
                    self._model = name
                    return True

            logger.warning(f"Model '{self._model}' not found. Available: {model_names}")
            return False

        except (requests.ConnectionError, requests.Timeout):
            return False
        except Exception as e:
            logger.warning(f"Connection check failed: {e}")
            return False

    @property
    def is_available(self) -> bool:
        return self._available

    @property
    def total_tokens(self) -> int:
        return self._total_tokens

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=3, max=30),
        retry=retry_if_exception_type((ConnectionError, TimeoutError)),
        reraise=True,
    )
    def _call_api(
        self,
        prompt: str,
        system_instruction: str = "",
        temperature: Optional[float] = None,
    ) -> str:
        """调用 Ollama /api/chat 端点"""
        if not self._available:
            raise RuntimeError(
                f"Ollama not available at {self._base_url}. "
                f"Ensure Ollama is running with model '{self._model}'."
            )

        temp = temperature if temperature is not None else self._settings.ollama.temperature

        messages: list[dict] = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self._model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": temp,
                "num_predict": 8192,
            },
        }

        try:
            resp = requests.post(
                f"{self._base_url}/api/chat",
                json=payload,
                timeout=self._settings.ollama.timeout,
            )
            resp.raise_for_status()
            data = resp.json()

            text = data.get("message", {}).get("content", "").strip()

            eval_count = data.get("eval_count", 0)
            prompt_eval_count = data.get("prompt_eval_count", 0)
            self._total_tokens += eval_count + prompt_eval_count

            if not text:
                logger.warning(f"Empty response from {self._model}")

            return text

        except requests.Timeout:
            raise TimeoutError(f"Ollama timeout after {self._settings.ollama.timeout}s")
        except requests.ConnectionError as e:
            raise ConnectionError(str(e)) from e
        except requests.HTTPError as e:
            status = getattr(e.response, "status_code", None)
            if status and status >= 500:
                raise ConnectionError(str(e)) from e
            raise

    def translate_block(
        self,
        block: Block,
        context_text: str = "",
        glossary_text: str = "",
    ) -> str:
        """翻译单个文本块，返回翻译文本"""
        # 跳过不需要翻译的类型
        if block.block_type in SKIP_BLOCK_TYPES:
            return block.source_text

        # 跳过 UI 截图 OCR
        if block.block_type == BlockType.PARAGRAPH and _is_ui_fragment(block.source_text):
            logger.debug(f"Skipping UI fragment: {block.block_id}")
            return block.source_text

        if not block.source_text.strip():
            return ""

        prompt = DRAFT_PROMPT_TEMPLATE.format(
            glossary_constraint=glossary_text or "（无特定术语约束）",
            context_section=context_text or "（无前文上下文）",
            block_instruction=_get_block_instruction(block),
            source_text=block.source_text,
        )

        translated = self._call_api(
            prompt=prompt,
            system_instruction=SYSTEM_INSTRUCTION,
        )

        if translated:
            cleaned = _strip_prompt_echo(translated)
            if cleaned != translated:
                logger.debug(
                    f"Stripped prompt echo from {block.block_id} "
                    f"({len(translated) - len(cleaned)} chars)"
                )
            translated = cleaned

        return translated

    def translate_table_cells(
        self,
        table_data: list[list[str]],
        glossary_text: str = "",
    ) -> list[list[str]]:
        """批量翻译表格单元格

        将整个表格打包为一次请求，减少 API 调用次数。
        """
        # 构建表格文本
        lines = []
        for row in table_data:
            lines.append(" | ".join(cell for cell in row))
        table_text = "\n".join(lines)

        prompt = TABLE_PROMPT_TEMPLATE.format(
            glossary_constraint=glossary_text or "",
            table_text=table_text,
        )

        translated = self._call_api(
            prompt=prompt,
            system_instruction=SYSTEM_INSTRUCTION,
        )

        if not translated:
            return table_data  # 翻译失败，返回原表

        # 解析翻译结果
        translated = _strip_prompt_echo(translated)
        result_lines = translated.strip().split("\n")
        result: list[list[str]] = []

        for line in result_lines:
            line = line.strip()
            if not line:
                continue
            # 去掉可能的行首/行尾 |
            if line.startswith("|"):
                line = line[1:]
            if line.endswith("|"):
                line = line[:-1]
            cells = [c.strip() for c in line.split("|")]
            result.append(cells)

        # 验证行数匹配
        if len(result) != len(table_data):
            logger.warning(
                f"Table translation row mismatch: "
                f"expected {len(table_data)}, got {len(result)}. Using original."
            )
            return table_data

        # 验证每行列数（宽松：允许多/少一列）
        for i, (orig_row, trans_row) in enumerate(zip(table_data, result)):
            if abs(len(orig_row) - len(trans_row)) > 1:
                logger.warning(f"Table row {i} column mismatch, keeping original row")
                result[i] = orig_row

        return result

    def translate_blocks(self, blocks: list[Block]) -> list[Block]:
        """翻译所有 blocks（主入口）

        - 文本块: 逐块翻译，维护滑动窗口上下文
        - REBUILD 表格: 批量翻译单元格
        """
        window_size = self._settings.translation.context_window_size
        recent_sources: list[str] = []
        recent_translations: list[str] = []

        translatable = [
            b for b in blocks
            if b.block_type not in SKIP_BLOCK_TYPES
            and (
                b.source_text.strip()
                # REBUILD 表格通过 table_data 翻译，source_text 可能为空
                or (b.block_type == BlockType.TABLE
                    and b.table_strategy == TableStrategy.REBUILD
                    and b.table_data)
            )
        ]

        for block in tqdm(translatable, desc="翻译中", unit="block"):
            # 获取术语约束（表格用 table_data 中的文本匹配）
            glossary_text = ""
            if self._glossary and self._glossary.available:
                if block.block_type == BlockType.TABLE and block.table_data:
                    match_text = " ".join(
                        cell for row in block.table_data for cell in row
                    )
                else:
                    match_text = block.source_text
                terms = self._glossary.get_relevant_terms(match_text)
                forbidden = self._glossary.get_forbidden_terms(match_text)
                glossary_text = self._glossary.format_glossary_constraint(
                    terms, forbidden, self._settings.translation.max_glossary_terms
                )

            # 表格翻译
            if (
                block.block_type == BlockType.TABLE
                and block.table_strategy == TableStrategy.REBUILD
                and block.table_data
            ):
                block.table_data_translated = self.translate_table_cells(
                    block.table_data, glossary_text
                )
                block.translated_text = "[TABLE:REBUILD]"
                continue

            # 构建上下文
            context_text = ""
            if self._glossary and recent_sources:
                context_text = self._glossary.format_context_paragraphs(
                    recent_sources, recent_translations
                )

            # 翻译
            translated = self.translate_block(block, context_text, glossary_text)
            block.translated_text = translated

            # 更新滑动窗口
            if translated and block.block_type not in SKIP_BLOCK_TYPES:
                recent_sources.append(block.source_text)
                recent_translations.append(translated)
                if len(recent_sources) > window_size:
                    recent_sources = recent_sources[-window_size:]
                    recent_translations = recent_translations[-window_size:]

        logger.info(
            f"Translation complete: {len(translatable)} blocks, "
            f"total tokens: {self._total_tokens}"
        )
        return blocks
