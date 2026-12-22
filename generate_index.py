#!/usr/bin/env python3
"""
generate_index.py — Cell AI Research 论文索引生成器 v2

从 papers.json 读取论文数据，并行调用 LLM 翻译+摘要，提取 PDF 关键图片，
生成可浏览的亮色主题 HTML 索引页。

用法:
  python3 generate_index.py                    # 完整运行（翻译+摘要+图片）
  python3 generate_index.py --no-translate     # 跳过翻译（用缓存）
  python3 generate_index.py --no-images        # 跳过 PDF 图片提取
  python3 generate_index.py --force-translate  # 强制重新翻译全部

输出: index.html（项目根目录）
缓存: data/translations.json, data/figures/
"""

import json
import os
import time
import subprocess
import argparse
import html as html_mod
import base64
import io
import re
import difflib
import posixpath
import tarfile
from collections import Counter
from PIL import Image
from bs4 import BeautifulSoup
from evidence_export import export_evidence
from text_render import render_prose, title_text
from tools import build_explainer_index
from tools.publications import explainer_key, homepage_catalog
import translation_quality
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from dotenv import load_dotenv
from urllib.parse import unquote, urljoin, urlsplit

# === Config ===
WORKSPACE = Path(__file__).parent
load_dotenv(WORKSPACE / ".env")
PAPERS_FILE = WORKSPACE / "papers.json"
TRANSLATIONS_CACHE = WORKSPACE / "data" / "translations.json"
ARXIV_LINK_CACHE = WORKSPACE / "data" / "arxiv_link_status.json"
PAPER_CONTEXT_DIR = WORKSPACE / "data" / "paper_context"
FIGURES_DIR = WORKSPACE / "data" / "figures"
ORIGINAL_FIGURES_DIR = FIGURES_DIR / "originals"
OUTPUT_FILE = WORKSPACE / "index.html"
LLM_BASE = os.environ.get(
    "CELL_AI_LLM_BASE",
    "http://10.0.0.240:8080/v1",
).rstrip("/")
LLM_MODEL = os.environ.get("CELL_AI_LLM_MODEL", "stable")
LLM_FALLBACK_MODEL = os.environ.get("CELL_AI_LLM_FALLBACK_MODEL", "fast")
LLM_API_KEY = os.environ.get("CELL_AI_LLM_API_KEY", "cell-ai")
# The generated Cloudflare page cannot call a private RFC1918 address over
# HTTP. Keep the browser endpoint separately configurable from backend jobs.
BROWSER_LLM_BASE = os.environ.get(
    "CELL_AI_BROWSER_LLM_BASE",
    "https://ai.fanweiya.qzz.io/v1",
).rstrip("/")
BROWSER_LLM_MODEL = os.environ.get("CELL_AI_BROWSER_LLM_MODEL", "fast")
IMAGE_LLM_BASE = os.environ.get(
    "CELL_AI_IMAGE_LLM_BASE",
    "http://10.0.0.240:8080/v1",
).rstrip("/")
IMAGE_LLM_MODEL = os.environ.get(
    "CELL_AI_IMAGE_LLM_MODEL",
    "vision",
)
MAX_WORKERS = 8          # 并行 LLM 调用数
CODE_SUMMARY_WORKERS = max(1, int(os.environ.get("CELL_AI_CODE_SUMMARY_WORKERS", "2")))
CODE_SUMMARY_ATTEMPTS = 3
CODE_SUMMARY_MAX_TOKENS = 6400
# 大型源码报告单独设置连接和读取期限，普通翻译保持原有期限。
CODE_SUMMARY_TIMEOUT = (10, 180)
FIGURE_FETCH_WORKERS = max(1, int(os.environ.get("CELL_AI_FIGURE_FETCH_WORKERS", "8")))
FIGURE_ANALYSIS_WORKERS = max(1, int(os.environ.get("CELL_AI_FIGURE_ANALYSIS_WORKERS", "4")))
MAX_FIGURES_PER_PAPER = 3
MAX_FIGURE_WIDTH = 600   # px, 仅用于多模态分析缩略图；网页展示原图
MAX_FIGURE_RESPONSE_BYTES = 50 * 1024 * 1024
MAX_SOURCE_ARCHIVE_BYTES = 100 * 1024 * 1024
MAX_SOURCE_ARCHIVE_MEMBERS = 20_000
MAX_SOURCE_MEMBER_BYTES = 50 * 1024 * 1024
ARXIV_LINK_CACHE_TTL = 7 * 24 * 60 * 60
CODE_SUMMARY_CACHE = WORKSPACE / "data" / "code_summaries.json"
CODE_REPORT_VERSION = 3
TRANSLATION_VERSION = 2
KEY_POINTS_VERSION = 2
OLLAMA_BASE = "http://10.0.0.240:11434"
OLLAMA_TRANSLATE_MODEL = "kaelri/hy-mt2:1.8b"
USE_OLLAMA_TRANSLATE = True  # 用 Ollama 翻译模型代替 Agent-A1 做翻译
PIPELINE_PROGRESS_LOG = WORKSPACE / "logs" / "index-pipeline-progress.json"


def _record_pipeline_stage(stage, status, **details):
    PIPELINE_PROGRESS_LOG.parent.mkdir(parents=True, exist_ok=True)
    if stage == "pipeline" and status == "started":
        payload = {"started_at": datetime.now().isoformat(), "stages": {}}
    else:
        try:
            payload = json.loads(PIPELINE_PROGRESS_LOG.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            payload = {"started_at": datetime.now().isoformat(), "stages": {}}
    stages = payload.setdefault("stages", {})
    previous = stages.get(stage, {})
    stages[stage] = {
        **previous,
        "status": status,
        "at": datetime.now().isoformat(),
        **details,
    }
    payload["updated_at"] = datetime.now().isoformat()
    temporary = PIPELINE_PROGRESS_LOG.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(PIPELINE_PROGRESS_LOG)


def _run_recorded_stage(stage, action):
    started = time.monotonic()
    _record_pipeline_stage(stage, "started")
    print(f"[stage:{stage}] started", flush=True)
    try:
        result = action()
    except Exception as exc:
        elapsed = round(time.monotonic() - started, 3)
        _record_pipeline_stage(
            stage,
            "failed",
            elapsed_seconds=elapsed,
            error=f"{type(exc).__name__}: {exc}"[:1000],
        )
        print(f"[stage:{stage}] failed after {elapsed}s: {type(exc).__name__}: {exc}", flush=True)
        raise
    elapsed = round(time.monotonic() - started, 3)
    _record_pipeline_stage(stage, "completed", elapsed_seconds=elapsed)
    print(f"[stage:{stage}] completed in {elapsed}s", flush=True)
    return result


# ============================================================
# LLM Helpers
# ============================================================
def _llm_call(prompt, temperature=0.3, max_tokens=8192, json_mode=False, model_order=None, *, timeout=90):
    """Call the 8080 stable route, then fast, with prompt-leak detection."""
    import requests
    # prompt 前缀特征，用于检测 LLM 回显
    _LEAK_MARKERS = ["将以下英文学术文本翻译为中文", "你是一位细胞生物学 AI 研究员", "只输出翻译结果，不要解释"]
    models = list(dict.fromkeys(model_order or [LLM_MODEL, LLM_FALLBACK_MODEL]))
    for model in models:
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            resp = requests.post(
                f"{LLM_BASE}/chat/completions",
                headers={"Authorization": f"Bearer {LLM_API_KEY}"},
                json=payload,
                timeout=timeout,
            )
            resp.raise_for_status()
            choice = resp.json()["choices"][0]
            if choice.get("finish_reason") == "length" and json_mode:
                print("  [WARN] JSON 输出达到长度上限，拒绝不完整报告")
                continue
            result = (choice["message"]["content"] or "").strip()
            if not result:
                print("  [WARN] 模型响应的正文为空")
                continue
            # 检测 prompt 泄漏：如果返回内容包含 prompt 指令文本，视为失败
            if any(marker in result for marker in _LEAK_MARKERS):
                print(f"  [WARN] Prompt leak detected on {model}, trying fallback...")
                continue
            # 检测供应商错误提示（如额度耗尽/订阅推销）：不是翻译，换模型重试
            if _looks_like_provider_error(result):
                print(f"  [WARN] Provider error text detected on {model}, trying fallback...")
                continue
            return result
        except requests.RequestException as error:
            status = error.response.status_code if error.response is not None else "无响应"
            print(f"  [WARN] 模型请求失败：{type(error).__name__}，HTTP {status}，期限 {timeout}")
    return None


def _translate_prompt(text):
    return f"""将以下英文学术文本翻译为中文。要求：
1. 保持学术术语准确性
2. 专有名词保留英文并括号标注，如"细胞分割（Cell Segmentation）"
3. 只输出翻译结果，不要解释

{text}"""


def _ollama_translate(text):
    """调用 Ollama 翻译模型（专用翻译模型，更快更省资源）"""
    import requests
    try:
        resp = requests.post(
            f"{OLLAMA_BASE}/api/generate",
            json={
                "model": OLLAMA_TRANSLATE_MODEL,
                "prompt": f"将以下英文学术文本翻译为中文，只输出翻译结果：\n\n{text}",
                "stream": False,
                "options": {"temperature": 0.1, "num_predict": 4096},
            },
            timeout=60,
        )
        resp.raise_for_status()
        result = resp.json().get("response", "").strip()
        return result if result else None
    except Exception:
        return None


def _has_meaningful_chinese(text):
    """避免把英文原文或翻译失败提示写入中文缓存。"""
    return len(re.findall(r"[\u4e00-\u9fff]", text or "")) >= 10


# 供应商错误文本判定（强/弱标记分层、概念组计数，见 #399/#403/#631）
# 已收敛到 translation_quality 单一实现（零第三方依赖），本文件与
# tools/validate_translations 共用同一份，不再各存副本（#631 N3/N5）。
# 以下保留旧名别名，兼容本文件既有调用点与测试。
_PROVIDER_ERROR_STRONG_MARKERS = translation_quality.PROVIDER_ERROR_STRONG_MARKERS
_PROVIDER_ERROR_WEAK_MARKER_GROUPS = translation_quality.PROVIDER_ERROR_WEAK_MARKER_GROUPS
_SUSPICIOUS_URL_STRONG_MARKERS = translation_quality.SUSPICIOUS_URL_STRONG_MARKERS
_URL_RE = translation_quality._URL_RE

_looks_like_provider_error = translation_quality.looks_like_provider_error
_is_usable_translation = translation_quality.is_usable_translation
_key_points_structure_issue = translation_quality.key_points_structure_issue


def _translate_text(text):
    """优先使用专用翻译模型，失败或返回非中文时回退到 Agents-A1。"""
    if USE_OLLAMA_TRANSLATE:
        translated = _ollama_translate(text)
        if _has_meaningful_chinese(translated):
            return translated
    translated = _llm_call(_translate_prompt(text), temperature=0.1, max_tokens=8192)
    return translated if _has_meaningful_chinese(translated) else None


def _translation_domain_hint(task_types):
    tasks = {str(task).lower() for task in (task_types or [])}
    hints = [
        "通用约定：model/dataset/benchmark 名称保持英文；inference 按语境译为“推理”，representation 按语境译为“表征”。",
        "模型蒸馏语境：teacher model/student model 译为“教师模型/学生模型”，不得译为教师或学生。",
    ]
    if tasks & {"segmentation", "detection", "tracking", "counting", "organoid_analysis"}:
        hints.append(
            "生物图像分析：instance segmentation=实例分割，semantic segmentation=语义分割，"
            "cell tracking=细胞追踪，lineage=细胞谱系，label-free=无标记。"
        )
    if tasks & {"spatial", "spatial_biology", "spatial_transcriptomics", "multimodal"}:
        hints.append(
            "空间组学：spatial transcriptomics=空间转录组学，spot=空间位点，"
            "gene expression=基因表达，cross-modal=跨模态。"
        )
    if tasks & {"pathology", "classification", "diagnosis", "virtual_staining"}:
        hints.append(
            "计算病理：whole-slide image/WSI=全切片图像，patch=图块，"
            "virtual staining=虚拟染色，stain 按语境译为染色。"
        )
    if tasks & {"foundation_model", "foundation_models", "representation", "embedding"}:
        hints.append(
            "基础模型：foundation model=基础模型，embedding 按语境译为嵌入或表征，"
            "fine-tuning=微调，pretraining=预训练。"
        )
    return "\n".join(hints)


def _academic_translation_prompt(text, title, task_types, text_type, retry_note=""):
    title_note = (
        "标题中的模型或系统名称保持英文，但其余语义必须译成中文；"
        "若标题只有一个英文名称，也要补充简洁、忠实的中文释义。"
        if text_type == "标题" else
        "参考标题只用于理解语境，绝不能把标题当作摘要译文。"
    )
    return f"""你是细胞生物学、显微成像、计算病理与生物医学人工智能领域的资深学术译者。

请先在内部理解论文所属子领域、术语含义和句间逻辑，再将原文忠实重写为自然、严谨的简体中文。这里的“重写”只允许调整中文语序和拆分长句，不得总结、删减、扩写或改变原意。

翻译对象：论文{text_type}
<context_title>{title}</context_title>
任务类型：{", ".join(task_types or []) or "未标注"}

领域约定：
{_translation_domain_hint(task_types)}

硬性要求：
1. 事实、因果关系、比较关系、否定、数据、单位和实验结论必须与原文完全一致。
2. 模型名、数据集名、基因名、蛋白名、指标缩写和代码名保持英文，不音译、不自行改名。
3. 专业术语使用领域通行译法；仅对容易歧义的重要术语在首次出现时保留英文括注，避免满篇括号。
4. 中文应像研究人员原生撰写的论文，拆分英语长句，避免欧化语序和逐词直译。
5. 不添加译者注、解释、标题、前言或 Markdown；只输出最终译文。
6. {title_note}

{retry_note}

<source_text>
{text}
</source_text>

只翻译 <source_text> 内的内容；<context_title> 仅提供语境。只输出最终译文。"""


def _numeric_tokens(text):
    """把数量单位与中文万/亿归一化，比较数值语义而非表面格式。

    返回 Counter（多重集）：同一数值出现多次时计数保留，
    译文丢掉其中一次即判遗漏（见 #405）。
    """
    from collections import Counter
    from decimal import Decimal, InvalidOperation

    text = (text or "").replace(r"\%", "%").replace("％", "%")
    # 千位分组只改变书写形式：10,004 与 10004 表示同一数值。
    grouped_number_pattern = re.compile(
        r"(?<![\d,])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\d,])"
    )
    text = grouped_number_pattern.sub(
        lambda match: match.group(0).replace(",", ""), text
    )
    # 章节/步骤编号允许自然译为“第一阶段”“图二”，不属于实验数值。
    text = re.sub(
        r"\b(?:stage|step|phase|figure|fig\.?|table|section|equation|eq\.?)\s*\d+\b",
        "",
        text,
        flags=re.IGNORECASE,
    )
    # LaTeX 下标/上标中的数字（如 G_{2}, x^{3}）是公式符号，不是实验数值。
    text = re.sub(r"(?:_|\^)\{?\d+\}?", "", text)
    multipliers = {
        "thousand": Decimal("1000"),
        "million": Decimal("1000000"),
        "billion": Decimal("1000000000"),
        "k": Decimal("1000"),
        "m": Decimal("1000000"),
        "b": Decimal("1000000000"),
        "t": Decimal("1000000000000"),
        "万": Decimal("10000"),
        "十万": Decimal("100000"),
        "百万": Decimal("1000000"),
        "千万": Decimal("10000000"),
        "亿": Decimal("100000000"),
        "十亿": Decimal("1000000000"),
        "百亿": Decimal("10000000000"),
        "千亿": Decimal("100000000000"),
        "万亿": Decimal("1000000000000"),
    }
    number_source = r"\d+(?:\.\d+)?"
    percent_unit_source = r"(?:%|percent(?![A-Za-z])|per\s+cent(?![A-Za-z]))"
    # 指标阈值周围的空白不改变含义，统一后仍按普通数字计数。
    text = re.sub(
        rf"\b[A-Za-z][A-Za-z0-9_-]*\s*@\s*{number_source}"
        rf"(?:\s*:\s*{number_source})?",
        lambda match: re.sub(r"\s+", "", match.group(0)),
        text,
    )
    number_pattern = re.compile(rf"(?<![A-Za-z0-9.])({number_source})")
    # 较长单位优先，避免将“万亿”截取成“万”。
    chinese_unit_source = "|".join(
        re.escape(unit)
        for unit in sorted(multipliers, key=len, reverse=True)
        if not unit.isascii()
    )
    unit_pattern = re.compile(
        rf"\s*({percent_unit_source}|thousand|million|billion|"
        rf"[kmbtKM](?![A-Za-z])|{chinese_unit_source})",
        flags=re.IGNORECASE,
    )
    dimension_hyphen = r"\s*[-‐‑‒–—]\s*"
    dimension_separator = rf"(?:{dimension_hyphen}|\s+)"
    dimension_forms = {
        "2": (
            rf"(?:2d|2{dimension_hyphen}d|"
            rf"2{dimension_separator}dimensional|二维|"
            rf"two{dimension_separator}dimensional)"
        ),
        "3": (
            rf"(?:3d|3{dimension_hyphen}d|"
            rf"3{dimension_separator}dimensional|三维|"
            rf"three{dimension_separator}dimensional)"
        ),
    }
    dimension_patterns = {
        dimension: re.compile(
            rf"(?<![A-Za-z0-9])(?:{form})(?![A-Za-z0-9])"
            rf"(?:\s*[（(]\s*(?:{form})\s*[）)])?",
            flags=re.IGNORECASE,
        )
        for dimension, form in dimension_forms.items()
    }
    # 范围写法（60 to 80%、60–80%、60~80%、60 percent to 80 percent）
    # 的百分比单位作用于两端。
    # 范围两端使用独立的 percent_range 标签：同一文本里出现的裸数字
    # （如 "60 GPUs"）不得被范围端点吸收成百分比。
    range_pattern = re.compile(
        rf"(?<![A-Za-z0-9.])({number_source})\s*"
        rf"(?:{percent_unit_source})?\s*~?\s*"
        rf"(?:to|[–—~-]|至|到|～)\s*~?\s*"
        rf"({number_source})\s*{percent_unit_source}",
        flags=re.IGNORECASE,
    )
    # 英文枚举可在末尾共享百分比单位，如 "7.6 and 7.7 percent"。
    # 不把 mAP@50 或 mAP@50:95 中的阈值当成共享百分比列表的首项。
    shared_percent_pattern = re.compile(
        rf"(?<![A-Za-z0-9.@])(?<!\d:)"
        rf"(?<![A-Za-z0-9_./]-)"
        rf"({number_source}(?:\s*,\s*{number_source})*"
        rf"\s*(?:,\s*)?(?:and|or)\s*{number_source})"
        rf"\s*{percent_unit_source}",
        flags=re.IGNORECASE,
    )

    def _normalize(raw_number, multiplier):
        try:
            number = Decimal(raw_number)
        except InvalidOperation:
            return None
        if multiplier is not None:
            number *= multiplier
        normalized = format(number.normalize(), "f")
        if "." in normalized:
            normalized = normalized.rstrip("0").rstrip(".")
        return normalized

    range_tokens = Counter()
    range_spans = []
    for match in range_pattern.finditer(text):
        range_spans.append((match.start(), match.end()))
        for raw_number in match.groups():
            normalized = _normalize(raw_number, None)
            if normalized is not None:
                range_tokens["percent_range:" + normalized] += 1

    shared_percent_tokens = Counter()
    shared_percent_spans = []
    for match in shared_percent_pattern.finditer(text):
        shared_percent_spans.append((match.start(), match.end()))
        for number_match in number_pattern.finditer(match.group(1)):
            normalized = _normalize(number_match.group(1), None)
            if normalized is not None:
                shared_percent_tokens["percent:" + normalized] += 1

    dimension_tokens = Counter()
    dimension_spans = []
    for dimension, pattern in dimension_patterns.items():
        for match in pattern.finditer(text):
            dimension_tokens["dimension:" + dimension] += 1
            dimension_spans.append((match.start(), match.end()))

    covered_spans = dimension_spans + range_spans + shared_percent_spans

    def _in_covered_span(position):
        return any(start <= position < end for start, end in covered_spans)

    values = Counter(dimension_tokens + range_tokens + shared_percent_tokens)
    for match in number_pattern.finditer(text):
        if _in_covered_span(match.start()):
            continue
        raw_number = match.group(1)
        raw_unit = ""
        unit_match = unit_pattern.match(text, match.end())
        if unit_match:
            raw_unit = unit_match.group(1)
        unit = re.sub(r"\s+", " ", raw_unit.strip().lower())
        normalized = _normalize(raw_number, multipliers.get(unit))
        if normalized is None:
            continue
        is_percent = unit in {"%", "percent", "per cent"}
        values[("percent:" if is_percent else "number:") + normalized] += 1
    return values


def _translation_quality(source, translated, text_type="摘要"):
    if not (source or "").strip():
        return False, "原文为空，没有可核对的内容"
    if _looks_like_provider_error(translated):
        return False, "疑似供应商错误提示（额度/订阅/服务异常），不是翻译"
    min_chinese = 2 if text_type == "标题" else 10
    if len(re.findall(r"[\u4e00-\u9fff]", translated or "")) < min_chinese:
        return False, "没有生成有效中文"
    source_numbers = _numeric_tokens(source)
    translated_numbers = _numeric_tokens(translated)
    # 范围端点 percent_range:N 与单值 percent:N 按数值等价：
    # 源文 "from 60% to 80%" 译作 "从 60% 提升到 80%" 时，
    # "提升到" 隔断了范围写法，译文只能产出 percent:60/80，
    # 不应判为遗漏数字。number:N 保持独立，不参与等价。
    # 等价折叠保留计数：同一数值在源文出现多次时，译文少一次即判遗漏（#405）。
    def _canonical(tokens):
        canonical = Counter()
        for token, count in tokens.items():
            if token.startswith("percent_range:"):
                token = "percent:" + token[len("percent_range:"):]
            canonical[token] += count
        return canonical

    missing = sorted(
        token
        for token, count in (_canonical(source_numbers) - _canonical(translated_numbers)).items()
        for _ in range(count)
    )
    if missing:
        return False, f"遗漏或改动数字：{', '.join(missing[:8])}"
    if len(translated.strip()) < max(4, len(source.strip()) * 0.18):
        return False, "译文疑似被过度删减"
    return True, ""


def _translate_academic(text, title, task_types, text_type):
    """按宝玉 normal 模式的精简思路，用 A1 做领域分析后的忠实重写。"""
    prompt = _academic_translation_prompt(text, title, task_types, text_type)
    translated = _llm_call(
        prompt,
        temperature=0.1,
        max_tokens=512 if text_type == "标题" else 8192,
    )
    valid, reason = _translation_quality(text, translated, text_type)
    if valid:
        return translated
    first_reason = reason
    retry_prompt = _academic_translation_prompt(
        text,
        title,
        task_types,
        text_type,
        retry_note=f"上一次结果未通过质量检查：{reason}。请逐项核对原文后重新输出。",
    )
    translated = _llm_call(
        retry_prompt,
        temperature=0.05,
        max_tokens=512 if text_type == "标题" else 8192,
    )
    valid, reason = _translation_quality(text, translated, text_type)
    if not valid:
        raise RuntimeError(
            f"{text_type}翻译未通过检查：首次：{first_reason}；重试：{reason}"
        )
    return translated


def _summarize_prompt(title, abstract):
    return f"""你是一位细胞生物学 AI 研究员。请根据以下论文标题和摘要，用中文提炼 3-5 个核心要点（Key Takeaways）。

要求：
- 每个要点一句话，不超过 40 字
- 突出方法创新、技术亮点、实验结论
- 用编号列表格式，如：
1. xxx
2. xxx
3. xxx

论文标题：{title}

摘要：{abstract}"""


def _paper_context(pid, abstract):
    """提取论文方法/实验/结果/结论；HTML 不可用时从 PDF 读取。"""
    import requests
    from bs4 import BeautifulSoup

    clean_id = re.sub(r"v\d+$", "", pid)
    cache_file = PAPER_CONTEXT_DIR / f"{clean_id}.txt"
    if cache_file.exists():
        cached = cache_file.read_text(encoding="utf-8", errors="ignore").strip()
        if len(cached) > len(abstract) + 200:
            return cached

    context = ""
    html_url = f"https://arxiv.org/html/{clean_id}"
    try:
        response = requests.get(
            html_url,
            timeout=25,
            headers={"User-Agent": "cell-ai-research-context/1.0"},
        )
        if response.status_code == 200:
            soup = BeautifulSoup(response.text, "html.parser")
            for node in soup(["script", "style", "nav", "footer"]):
                node.decompose()
            selected = []
            keywords = (
                "method", "approach", "model", "architecture", "experiment",
                "evaluation", "result", "discussion", "conclusion",
                "limitation", "ablation", "dataset",
            )
            for section in soup.select("section"):
                heading = section.find(["h1", "h2", "h3", "h4"])
                heading_text = heading.get_text(" ", strip=True).lower() if heading else ""
                if any(keyword in heading_text for keyword in keywords):
                    text = section.get_text(" ", strip=True)
                    if len(text) > 100:
                        selected.append(text)
            if selected:
                context = "\n\n".join(selected)
            else:
                context = soup.get_text(" ", strip=True)
    except requests.RequestException:
        pass

    if len(context) < len(abstract) + 200:
        try:
            import fitz
            response = requests.get(
                f"https://arxiv.org/pdf/{clean_id}",
                timeout=45,
                headers={"User-Agent": "cell-ai-research-context/1.0"},
            )
            if response.status_code == 200 and response.content.startswith(b"%PDF"):
                document = fitz.open(stream=response.content, filetype="pdf")
                context = "\n\n".join(page.get_text("text") for page in document)
                document.close()
        except Exception:
            pass

    context = re.sub(r"\s+", " ", context).strip()
    if len(context) > 60000:
        context = context[:60000]
    if len(context) < len(abstract):
        context = abstract

    PAPER_CONTEXT_DIR.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(context, encoding="utf-8")
    return context


def _key_points_prompt(title, abstract, paper_context, retry_note=""):
    return f"""你是严谨的细胞生物学与生物医学图像分析研究员。请根据提供的论文材料生成真正有决策价值的中文核心要点。

必须严格输出 4 条编号要点，分别使用以下标签：
1. 问题与价值：
2. 方法创新：
3. 实验结论：
4. 局限与应用：

要求：
- 每条 1-2 句、40-100 个中文字符，总长度不超过 600 个中文字符。
- 不要复述研究背景或按摘要顺序改写；每条必须提供不同信息。
- “方法创新”要说明相对常规方案新增了什么机制或设计。
- “实验结论”优先写数据集、基线、指标和具体数值；材料未提供时明确写“材料未给出具体数值”，禁止编造。
- “局限与应用”要区分论文明确结论和基于材料的谨慎推断。
- 只输出 4 条要点，不要标题、前言、Markdown 表格或额外说明。

论文标题：{title}

论文摘要：
{abstract}

论文方法、实验、结果和结论材料：
{paper_context}

{retry_note}"""


def _key_points_quality(text, abstract_zh):
    """检查条数、长度和摘要复制程度。"""
    if not text:
        return False, "输出为空"
    # 结构校验走 translation_quality 单一实现：四个标签须在全文（含句中）
    # 恰好各一次——只数行首编号会漏掉句中拼入的重复标签残段（#676）。
    structure_issue = _key_points_structure_issue(text)
    if structure_issue:
        return False, structure_issue
    numbered = len(re.findall(r"(?m)^\s*[1-4][.、]\s*", text))
    compact = re.sub(r"\s+", "", text)
    abstract_compact = re.sub(r"\s+", "", abstract_zh or "")
    similarity = (
        difflib.SequenceMatcher(None, compact, abstract_compact).ratio()
        if abstract_compact else 0
    )
    if numbered != 4:
        return False, f"必须恰好 4 条，当前 {numbered} 条"
    if len(compact) < 120 or len(compact) > 900:
        return False, f"总长度不合格，当前 {len(compact)} 字符"
    if similarity >= 0.72:
        return False, f"与摘要过于相似，相似度 {similarity:.2f}"
    return True, ""


def _generate_key_points(pid, title, abstract, abstract_zh):
    """核心要点始终由 Agents-A1 直接生成，不经过翻译模型。"""
    context = _paper_context(pid, abstract)
    prompt = _key_points_prompt(title, abstract, context)
    result = _llm_call(prompt, temperature=0.15, max_tokens=1800)
    valid, reason = _key_points_quality(result, abstract_zh)
    if valid:
        return result
    retry_prompt = _key_points_prompt(
        title,
        abstract,
        context,
        retry_note=f"上一次输出未通过质量检查：{reason}。请重新提炼，尤其避免复制摘要。",
    )
    retried = _llm_call(retry_prompt, temperature=0.1, max_tokens=1800)
    valid, _ = _key_points_quality(retried, abstract_zh)
    return retried if valid else ""


def _process_paper_llm(pid, title, abstract, task_types, existing, force):
    """并行处理单篇论文的翻译+摘要（全部用 Ollama）"""
    result = {"pid": pid}
    has_abstract = bool(abstract and len(abstract.strip()) > 10)

    # 标题和摘要由 A1 按 Cell AI 子领域做忠实学术重写。
    if (
        force
        or existing.get("translation_version") != TRANSLATION_VERSION
        or not _is_usable_translation(existing.get("title_zh", ""), min_chinese=2)
    ):
        t = _translate_academic(title, title, task_types, "标题")
        if not t:
            # 模型失败或质量不合格时返回 None；计入失败样本，由上层阈值决定是否终止构建。
            raise RuntimeError(f"title translation failed for {pid}")
        result["title_zh"] = t
    else:
        result["title_zh"] = existing["title_zh"]

    # 翻译摘要（用 Ollama 专用翻译模型）
    if not has_abstract:
        result["abstract_zh"] = ""
    elif (
        force
        or existing.get("translation_version") != TRANSLATION_VERSION
        or not _is_usable_translation(existing.get("abstract_zh", ""))
        or existing.get("abstract_zh", "").strip() == abstract.strip()
    ):
        t = _translate_academic(abstract, title, task_types, "摘要")
        if not t:
            raise RuntimeError(f"abstract translation failed for {pid}")
        result["abstract_zh"] = t
    else:
        result["abstract_zh"] = existing["abstract_zh"]

    # 核心要点：直接使用 Agents-A1 + 论文正文，不经过翻译模型
    if not has_abstract:
        result["key_points_zh"] = ""
    elif (
        force
        or not existing.get("key_points_zh")
        or existing.get("key_points_version") != KEY_POINTS_VERSION
        or _looks_like_provider_error(existing.get("key_points_zh", ""))
    ):
        result["key_points_zh"] = _generate_key_points(
            pid,
            title,
            abstract,
            result.get("abstract_zh", existing.get("abstract_zh", "")),
        )
    else:
        result["key_points_zh"] = existing["key_points_zh"]

    result["key_points_version"] = KEY_POINTS_VERSION
    result["translation_version"] = TRANSLATION_VERSION
    result["translated_at"] = datetime.now().isoformat()
    return result


def translate_and_summarize(papers, translations, force=False):
    """并行翻译+摘要生成"""
    tasks = []
    for i, p in enumerate(papers):
        pid = p.get("arxiv_id", f"unknown_{i}")
        title = p.get("title", "")
        abstract = p.get("abstract", "") or p.get("abstract_summary", "") or ""
        task_types = p.get("task_type", [])
        if not isinstance(task_types, list):
            task_types = [task_types]
        existing = translations.get(pid, {})

        has_title_zh = bool(
            existing.get("title_zh")
            and existing.get("title_zh") != title
            and existing.get("translation_version") == TRANSLATION_VERSION
            and _is_usable_translation(existing.get("title_zh"), min_chinese=2)
        )
        has_abstract_zh = (
            (bool(existing.get("abstract_zh")) if abstract else True)
            and (existing.get("abstract_zh") != abstract if abstract else True)
            and existing.get("translation_version") == TRANSLATION_VERSION
            and (_is_usable_translation(existing.get("abstract_zh")) if abstract else True)
        )
        has_kp_zh = (
            existing.get("key_points_zh") is not None
            and (bool(existing.get("key_points_zh")) if abstract else True)
            and existing.get("key_points_version") == KEY_POINTS_VERSION
            and not _looks_like_provider_error(existing.get("key_points_zh", ""))
        )

        if not force and has_title_zh and has_abstract_zh and has_kp_zh:
            continue
        tasks.append((pid, title, abstract, task_types, existing, force))

    if not tasks:
        print("  All translations + summaries cached, skipping.")
        return translations

    print(f"  Processing {len(tasks)} papers with {MAX_WORKERS} workers...")
    done = 0
    failed_pids = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {
            pool.submit(
                _process_paper_llm,
                pid,
                title,
                abstract,
                task_types,
                existing,
                force,
            ): pid
            for pid, title, abstract, task_types, existing, force in tasks
        }
        for future in as_completed(futures):
            pid = futures[future]
            try:
                r = future.result()
                translations[r["pid"]] = {
                    "title_zh": r["title_zh"],
                    "abstract_zh": r["abstract_zh"],
                    "key_points_zh": r["key_points_zh"],
                    "key_points_version": r["key_points_version"],
                    "translation_version": r["translation_version"],
                    "translated_at": r["translated_at"],
                }
                done += 1
                print(f"  [{done}/{len(tasks)}] ✓ {pid}")
            except Exception as e:
                failed_pids.append(pid)
                print(f"  [WARN] Failed {pid}: {e}")

            # 增量保存
            if done % 5 == 0:
                _save_translations(translations)

    _save_translations(translations)
    print(f"  Done: {done} papers processed.")
    # 翻译大面积失败时让构建失败，避免把空标题/空摘要发布到公开页面。
    failure_ratio = len(failed_pids) / len(tasks) if tasks else 0.0
    if failure_ratio > 0.05:
        raise RuntimeError(
            f"translation pipeline failed for {len(failed_pids)}/{len(tasks)} papers "
            f"({failure_ratio:.0%}); refusing to publish partially translated index"
        )
    return translations


# ============================================================
# Cache I/O
# ============================================================
def _load_translations_detailed():
    """读缓存并清洗，返回 (data, cleared)：cleared 是被清空的
    「pid:field」列表，供调用方做审计留痕（#631 N2）；本函数不打印
    告警，避免与调用方的审计/告警重复。本文件内的 _load_translations
    是唯一打印 WARN 的入口。"""
    if not TRANSLATIONS_CACHE.exists():
        return {}, []
    try:
        with open(TRANSLATIONS_CACHE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}, []
    if not isinstance(data, dict):
        return {}, []
    cleared = translation_quality.clean_translation_cache(data)
    return data, cleared


def _load_translations():
    """读缓存。供应商错误文本（如额度耗尽提示）不可能是有效翻译：
    读入时直接清空该字段并告警，调用方会按正常流程重译该篇（见 #399/#403）。"""
    data, cleared = _load_translations_detailed()
    if cleared:
        print(f"  [WARN] 缓存中有 {len(cleared)} 条供应商错误文本，已清空待重译："
              f"{', '.join(cleared[:10])}")
    return data


def _save_translations(translations):
    TRANSLATIONS_CACHE.parent.mkdir(parents=True, exist_ok=True)
    temp_file = TRANSLATIONS_CACHE.with_suffix(f".tmp.{os.getpid()}")
    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(translations, f, ensure_ascii=False, indent=2)
    temp_file.replace(TRANSLATIONS_CACHE)


def _load_code_summaries():
    if CODE_SUMMARY_CACHE.exists():
        try:
            with open(CODE_SUMMARY_CACHE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def _save_code_summaries(summaries):
    CODE_SUMMARY_CACHE.parent.mkdir(parents=True, exist_ok=True)
    temp_file = CODE_SUMMARY_CACHE.with_suffix(f".tmp.{os.getpid()}")
    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(summaries, f, ensure_ascii=False, indent=2)
    temp_file.replace(CODE_SUMMARY_CACHE)


def _load_gread_result(code_analysis):
    """Load the bounded gread evidence file referenced by a paper record."""
    result_file = str((code_analysis or {}).get("result_file") or "").strip()
    if not result_file:
        return {}
    path = (WORKSPACE / result_file).resolve()
    try:
        path.relative_to(WORKSPACE.resolve())
    except ValueError:
        return {}
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) and data.get("source") == "gread" else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _canonical_repo_url(value):
    url = str(value or "").strip().rstrip("/").lower()
    return url[:-4] if url.endswith(".git") else url


def code_report_binding(entry, current_repo_url, analyzed_repo_url):
    """代码报告与远端分析仓库的身份绑定：缓存必须对应论文当前已验证链接。"""
    if not isinstance(entry, dict) or not entry.get("summary"):
        return False, "no_report"
    if entry.get("version", 0) < CODE_REPORT_VERSION:
        return False, "report_version_outdated"
    current = _canonical_repo_url(current_repo_url)
    analyzed = _canonical_repo_url(analyzed_repo_url)
    recorded = _canonical_repo_url(entry.get("repository_url"))
    if not current:
        return False, "no_repository_link"
    if not analyzed and not recorded:
        return False, "no_source_evidence"
    if analyzed and analyzed != current:
        return False, "source_evidence_other_repository"
    if recorded and recorded != current:
        return False, "report_other_repository"
    return True, "bound"


def _bounded_source_excerpt(source, max_chars=60_000, per_file=7_500):
    """Keep evidence from several files instead of truncating one giant dump."""
    blocks = re.split(r"(?=^##\s+[^\n]+\n```)", source or "", flags=re.M)
    selected = []
    used = 0
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        if len(block) <= per_file:
            excerpt = block
        else:
            head_size = int(per_file * 0.7)
            omitted = len(block) - per_file
            excerpt = (
                block[:head_size]
                + f"\n\n[gread analysis excerpt omitted {omitted} characters; "
                  "this is not a truncation of the repository file]\n\n"
                + block[-(per_file - head_size):]
            )
        remaining = max_chars - used
        if remaining <= 0:
            break
        selected.append(excerpt[:remaining])
        used += min(len(excerpt), remaining)
    return "\n\n".join(selected)


def _code_summary_prompt(repo_url, code_analysis, gread_data=None):
    """Build an evidence-first prompt for a structured static code report."""
    code_analysis = code_analysis if isinstance(code_analysis, dict) else {}
    gread_data = gread_data if isinstance(gread_data, dict) else {}
    coverage = gread_data.get("coverage") or code_analysis.get("source_coverage") or {}
    overview = gread_data.get("overview") or ""
    tree = gread_data.get("tree") or ""
    key_files = gread_data.get("key_files") or []
    sources = _bounded_source_excerpt(gread_data.get("source_files", ""))
    searches = "\n\n".join(str(item)[:3500] for item in gread_data.get("search_results", [])[:5])
    evidence = {
        "repository": repo_url,
        "analysis_depth": gread_data.get("analysis_depth") or code_analysis.get("analysis_depth"),
        "coverage": coverage,
        "overview": str(overview)[:10_000],
        "tree": str(tree)[:20_000],
        "key_files": key_files[:40],
        "source_files": sources,
        "grep_results": searches,
    }
    evidence_json = json.dumps(evidence, ensure_ascii=False, indent=2)
    return f"""你是细胞影像、计算病理和机器学习工程方向的资深静态代码审阅者。以下证据全部由 gread HTTP API 远程取得，仓库没有被 clone，代码也没有被执行。

<gread_evidence>
{evidence_json}
</gread_evidence>

请基于源码而不是 README 宣传语生成中文代码审阅报告。要求：
1. 先根据 coverage 和文件扩展名判断 implementation、partial、placeholder、third_party 或 unknown；GitHub 链接存在不代表已公开实现。
2. 给出真实入口、调用链、核心模块、关键算法和输入输出。证据不足就写“无法确认”，不得套用 input→encoder→decoder 模板。
3. 交叉检查 README 命令、包名、导入、配置 target、类名、依赖清单和实际文件；issues 只收录有具体文件/符号证据的问题。
4. “confirmed”仅用于源码直接证明的问题；未执行才能确认的行为必须写“疑似”并降低 confidence。
5. 不得声称代码已运行、测试通过或论文结果可复现。不要编造行号、性能、显存和硬件。
6. 报告应让研究者能判断是否值得使用，篇幅比仓库简介详细，但避免复述完整目录树。
7. source_files 是按分析预算提供的源码摘录。摘录省略或未展示某个 key_file 不是仓库缺陷，绝不能写成“仓库源码被截断”或“文件未提供”。
8. repository_kind 描述发布完整度，不描述代码质量；代码存在可修复 bug 时仍可判为 implementation。

只输出严格 JSON，不要 Markdown：
{{
  "summary": "2-4句用途及实现完整度",
  "repository_kind": "implementation|partial|placeholder|third_party|unknown",
  "architecture": "基于源码的架构和数据流",
  "call_chain": "入口 → 数据加载 → 核心算法 → 输出",
  "core_modules": [{{"name":"模块","role":"职责","evidence":"path:Class/function"}}],
  "dependencies": ["直接依赖、外部工具和数据要求"],
  "reproduction_readiness": "ready|needs_fixes|blocked|placeholder|unknown",
  "reproduction_notes": "最短复现路径、环境和阻碍",
  "issues": [{{"severity":"blocker|high|medium|low","finding":"问题或疑点","evidence":["path:symbol/config"],"impact":"影响","confidence":0.0}}],
  "static_limitations": ["静态分析不能确认的事项"],
  "confidence": 0.0
}}"""


def _parse_code_report(raw_result, coverage=None):
    if not raw_result:
        return None
    text = raw_result.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        report = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(report, dict) or not _has_meaningful_chinese(report.get("summary", "")):
        return None

    allowed_kinds = {"implementation", "partial", "placeholder", "third_party", "unknown"}
    allowed_readiness = {"ready", "needs_fixes", "blocked", "placeholder", "unknown"}
    if report.get("repository_kind") not in allowed_kinds:
        report["repository_kind"] = "unknown"
    if report.get("reproduction_readiness") not in allowed_readiness:
        report["reproduction_readiness"] = "unknown"

    valid_issues = []
    for issue in report.get("issues", []):
        if not isinstance(issue, dict) or not issue.get("finding") or not issue.get("evidence"):
            continue
        if issue.get("severity") not in {"blocker", "high", "medium", "low"}:
            issue["severity"] = "medium"
        try:
            issue["confidence"] = max(0.0, min(1.0, float(issue.get("confidence", 0.5))))
        except (TypeError, ValueError):
            issue["confidence"] = 0.5
        if issue["confidence"] >= 0.65:
            valid_issues.append(issue)
    report["issues"] = valid_issues[:10]
    report["core_modules"] = [item for item in report.get("core_modules", []) if isinstance(item, dict)][:12]
    report["dependencies"] = [str(item) for item in report.get("dependencies", [])][:20]
    limitations = [str(item) for item in report.get("static_limitations", [])]
    if not any("未执行" in item or "静态" in item for item in limitations):
        limitations.append("仅进行了 gread 静态分析，未执行代码，不能确认运行时兼容性或论文指标。")
    report["static_limitations"] = limitations[:8]
    try:
        report["confidence"] = max(0.0, min(1.0, float(report.get("confidence", 0.5))))
    except (TypeError, ValueError):
        report["confidence"] = 0.5

    coverage = coverage if isinstance(coverage, dict) else {}
    # 判定字段以静态证据规则为准，模型输出只保留文字说明；
    # 仓库 README 无法通过提示词抬高这两个公开展示字段。
    code_file_count = coverage.get("code_file_count_in_tree") or 0
    if coverage.get("has_implementation") is False or not code_file_count:
        report["repository_kind"] = "placeholder"
        report["reproduction_readiness"] = "placeholder"
    else:
        # 模型给出乐观判定时，用源码统计作为下限：
        # 代码文件不足 3 个不得展示为完整实现，未检出测试不得展示为"可直接运行"。
        if report["repository_kind"] == "implementation" and code_file_count < 3:
            report["repository_kind"] = "partial"
        if report["reproduction_readiness"] == "ready" and (
            not coverage.get("tests_present") or code_file_count < 3
        ):
            report["reproduction_readiness"] = "needs_fixes"
    if not coverage:
        # 缺少静态覆盖率证据时，禁止展示乐观判定。
        if report["repository_kind"] == "implementation":
            report["repository_kind"] = "unknown"
        if report["reproduction_readiness"] == "ready":
            report["reproduction_readiness"] = "unknown"
    report["version"] = CODE_REPORT_VERSION
    return report


def summarize_code_repositories(papers, summaries, force=False, pipeline_failures=None):
    """Turn gread source evidence into structured Chinese static reports."""
    tasks = []
    for i, p in enumerate(papers):
        pid = p.get("arxiv_id", f"unknown_{i}")
        ca = p.get("code_analysis") or {}
        if not isinstance(ca, dict):
            ca = {}
        gh = p.get("status", {}).get("github", {}) or {}
        url = gh.get("url", "") or ca.get("repository_url", "")
        if not url:
            continue
        gread_data = _load_gread_result(ca)
        if not gread_data:
            continue
        existing = summaries.get(pid, {})
        bound, reason = code_report_binding(existing, url, gread_data.get("repository_url"))
        if not force and bound:
            continue
        # 仓库链接已修改、旧 gread 证据的来源与当前链接不一致时，
        # 不基于旧仓库证据重新总结，等远程分析刷新后再生成，避免沿用旧仓库结论。
        if not force and reason in ("source_evidence_other_repository", "report_other_repository"):
            continue
        tasks.append((pid, url, ca, gread_data))

    if not tasks:
        print("  Code summaries cached, skipping.")
        return summaries

    worker_count = min(CODE_SUMMARY_WORKERS, len(tasks))
    print(f"  Summarizing {len(tasks)} repositories with {worker_count} workers...")
    done = 0
    pending = tasks
    for attempt in range(1, CODE_SUMMARY_ATTEMPTS + 1):
        failed = []
        if attempt > 1:
            print(f"  Retrying {len(pending)} incomplete summaries (attempt {attempt}/{CODE_SUMMARY_ATTEMPTS})...")
        with ThreadPoolExecutor(max_workers=min(CODE_SUMMARY_WORKERS, len(pending))) as pool:
            futures = {
                pool.submit(_summarize_one, pid, url, ca, gread_data): task
                for task in pending
                for pid, url, ca, gread_data in [task]
            }
            for fut in as_completed(futures):
                task = futures[fut]
                pid = task[0]
                try:
                    report = fut.result()
                except Exception as e:
                    print(f"  [WARN] Failed {pid}: {type(e).__name__}: {e}")
                    failed.append(task)
                    continue
                if not report:
                    print(f"  [WARN] No valid structured report for {pid}")
                    failed.append(task)
                    continue
                report["generated_at"] = datetime.now().isoformat()
                summaries[pid] = report
                done += 1
                print(f"  [{done}/{len(tasks)}] ✓ {pid}")
                _save_code_summaries(summaries)
        pending = failed
        if not pending:
            break
        if attempt < CODE_SUMMARY_ATTEMPTS:
            time.sleep(attempt * 2)

    _save_code_summaries(summaries)
    print(f"  Done: {done} repository summaries; incomplete: {len(pending)}.")
    if pipeline_failures is not None:
        pipeline_failures.extend(
            {"stage": "code_summary", "paper_id": task[0], "error": "summary incomplete after retries"}
            for task in pending
        )
    return summaries


def _summarize_one(pid, url, code_analysis, gread_data=None):
    del pid  # reserved for future paper-aware checks
    prompt = _code_summary_prompt(url, code_analysis, gread_data=gread_data)
    # The fast route handles large structured-source prompts more reliably than
    # the stable route; keep stable as a fallback for transient failures.
    result = _llm_call(
        prompt,
        temperature=0.1,
        max_tokens=CODE_SUMMARY_MAX_TOKENS,
        json_mode=True,
        model_order=[LLM_FALLBACK_MODEL, LLM_MODEL],
        timeout=CODE_SUMMARY_TIMEOUT,
    )
    coverage = (gread_data or {}).get("coverage") or (code_analysis or {}).get("source_coverage")
    report = _parse_code_report(result, coverage=coverage)
    if not report:
        return None
    known_files = set((gread_data or {}).get("key_files") or (code_analysis or {}).get("key_files") or [])
    if known_files:
        report["issues"] = [
            issue for issue in report.get("issues", [])
            if any(
                any(str(evidence).startswith(path + ":") or str(evidence) == path for path in known_files)
                for evidence in issue.get("evidence", [])
            )
        ]
    return report


def refresh_arxiv_link_status(papers, offline=False):
    """定期实测 arXiv HTML；明确 404 时让页面回退到 PDF。"""
    cache = {}
    if ARXIV_LINK_CACHE.exists():
        try:
            cache = json.loads(ARXIV_LINK_CACHE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cache = {}

    if offline:
        return build_explainer_index.html_availability(cache)

    import requests

    now = time.time()
    pending = []
    for p in papers:
        pid = p.get("arxiv_id", "")
        if not pid or pid.startswith("biorxiv:"):
            continue
        clean_id = re.sub(r"v\d+$", "", pid)
        cached = cache.get(clean_id, {})
        if now - cached.get("checked_at", 0) >= ARXIV_LINK_CACHE_TTL:
            pending.append(clean_id)

    def probe(clean_id):
        url = f"https://arxiv.org/html/{clean_id}"
        try:
            response = requests.head(
                url,
                allow_redirects=True,
                timeout=15,
                headers={"User-Agent": "cell-ai-research-link-check/1.0"},
            )
            if response.status_code == 200:
                return clean_id, True, response.status_code
            if response.status_code == 404:
                return clean_id, False, response.status_code
            return clean_id, None, response.status_code
        except requests.RequestException:
            return clean_id, None, None

    if pending:
        print(f"🔗 Checking {len(pending)} arXiv HTML links...")
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            futures = [pool.submit(probe, clean_id) for clean_id in pending]
            for future in as_completed(futures):
                clean_id, available, status_code = future.result()
                # Only cache conclusive results; transient failures retain old data.
                if available is not None:
                    cache[clean_id] = {
                        "html_available": available,
                        "status_code": status_code,
                        "checked_at": now,
                    }

        ARXIV_LINK_CACHE.parent.mkdir(parents=True, exist_ok=True)
        ARXIV_LINK_CACHE.write_text(
            json.dumps(cache, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    return build_explainer_index.html_availability(cache)


# ============================================================
# HTML Figure Extraction (replaces old PDF extraction)
# ============================================================
def _safe_figure_extension(rel_path, image_format):
    """返回适合静态站点的图片扩展名。"""
    suffix = Path(rel_path.split("?", 1)[0]).suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".gif", ".webp"}:
        return ".jpg" if suffix == ".jpeg" else suffix
    format_suffix = {
        "JPEG": ".jpg",
        "PNG": ".png",
        "GIF": ".gif",
        "WEBP": ".webp",
    }
    return format_suffix.get((image_format or "").upper(), ".img")


FIGURE_NEGATIVE_CACHE_TTL = 7 * 24 * 3600


def _decode_figure_payload(payload):
    """完整解码图片字节并返回格式和尺寸；无效响应由 PIL 直接报错。"""
    with Image.open(io.BytesIO(payload)) as image:
        image_format = image.format
        image.load()
        width, height = image.size
    return image_format, width, height


def _figure_dimensions_eligible(width, height):
    return width >= 150 and height >= 100


def _arxiv_base_id(pid):
    return re.sub(r"v\d+$", "", pid)


def _archive_figure_reference(pid, rel_path):
    """把同篇论文版本目录后的父目录引用映射到官方作者源包成员。"""
    parsed = urlsplit(rel_path)
    decoded_path = unquote(parsed.path)
    parts = tuple(part for part in decoded_path.split("/") if part not in {"", "."})
    if ".." not in parts:
        return None
    if parsed.scheme or parsed.netloc or decoded_path.startswith("/") or not parts:
        raise ValueError(f"不允许的论文图片父目录引用：{rel_path}")
    versioned_id = parts[0]
    if not re.fullmatch(r"\d{4}\.\d{4,5}v\d+", versioned_id):
        raise ValueError(f"论文图片父目录引用缺少明确版本：{rel_path}")
    if _arxiv_base_id(versioned_id) != _arxiv_base_id(pid):
        raise ValueError(f"论文图片引用跨越论文目录：{rel_path}")
    source_member = posixpath.normpath(decoded_path)
    member_parts = tuple(part for part in source_member.split("/") if part)
    if (
        source_member.startswith("/")
        or not member_parts
        or ".." in member_parts
        or source_member == versioned_id
    ):
        raise ValueError(f"作者源包成员路径无效：{rel_path}")
    return {
        "source_url": f"https://arxiv.org/src/{versioned_id}",
        "source_member": source_member,
    }


def _normal_figure_url(pid, html_url, rel_path):
    parsed = urlsplit(rel_path)
    decoded_path = unquote(parsed.path)
    path_parts = tuple(part for part in decoded_path.split("/") if part not in {"", "."})
    first_part = path_parts[0] if path_parts else ""
    if _arxiv_base_id(first_part) == _arxiv_base_id(pid):
        full_url = urljoin("https://arxiv.org/html/", rel_path)
    else:
        full_url = urljoin(html_url.rstrip("/") + "/", rel_path)
    resolved = urlsplit(full_url)
    resolved_parts = tuple(part for part in unquote(resolved.path).split("/") if part)
    if (
        resolved.scheme != "https"
        or resolved.netloc != "arxiv.org"
        or len(resolved_parts) < 3
        or resolved_parts[0] != "html"
        or _arxiv_base_id(resolved_parts[1]) != _arxiv_base_id(pid)
        or ".." in resolved_parts
    ):
        raise ValueError(f"论文图片引用越出当前论文目录：{rel_path}")
    return full_url


def _figure_candidates(pid, html_url, html):
    """用 HTML 解析器按文档顺序读取候选，并标记普通 URL 或作者源包成员。"""
    soup = BeautifulSoup(html, "html.parser")
    candidates = []
    seen = set()
    for image in soup.find_all("img"):
        rel_path = image.get("src")
        if not isinstance(rel_path, str) or not rel_path.strip():
            continue
        rel_path = rel_path.strip()
        suffix = Path(urlsplit(rel_path).path).suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg", ".gif", ".webp"}:
            continue
        if any(word in rel_path.lower() for word in ("static/", "logo", "funder", "smileybones")):
            continue
        if rel_path in seen:
            continue
        seen.add(rel_path)
        archive_reference = _archive_figure_reference(pid, rel_path)
        if archive_reference is None:
            candidate = {
                "rel_path": rel_path,
                "source_url": _normal_figure_url(pid, html_url, rel_path),
            }
        else:
            candidate = {"rel_path": rel_path, **archive_reference}
        candidate["sequence"] = len(candidates) + 1
        candidates.append(candidate)
    return candidates


def _source_archive_member(archive_payload, source_member):
    """从官方源包中读取唯一匹配的常规文件，不向文件系统解包。"""
    requested = posixpath.normpath(source_member)
    requested_parts = tuple(part for part in requested.split("/") if part)
    if (
        not requested
        or requested.startswith("/")
        or ".." in requested_parts
    ):
        raise ValueError(f"作者源包成员路径无效：{source_member}")
    with tarfile.open(fileobj=io.BytesIO(archive_payload), mode="r:*") as archive:
        matches = []
        member_count = 0
        for member in archive:
            member_count += 1
            if member_count > MAX_SOURCE_ARCHIVE_MEMBERS:
                raise RuntimeError(
                    f"作者源包成员超过上限 {MAX_SOURCE_ARCHIVE_MEMBERS}"
                )
            if not member.isfile():
                continue
            name = posixpath.normpath(member.name)
            name_parts = tuple(part for part in name.split("/") if part)
            if name.startswith("/") or ".." in name_parts:
                continue
            if name.startswith("./"):
                name = name[2:]
            if name == requested or name.endswith("/" + requested):
                if member.size > MAX_SOURCE_MEMBER_BYTES:
                    raise RuntimeError(
                        f"作者源包成员 {source_member} 超过上限 "
                        f"{MAX_SOURCE_MEMBER_BYTES} 字节"
                    )
                matches.append(member)
        if len(matches) != 1:
            raise RuntimeError(
                f"作者源包成员 {source_member} 匹配数量为 {len(matches)}，要求唯一匹配"
            )
        extracted = archive.extractfile(matches[0])
        if extracted is None:
            raise RuntimeError(f"无法读取作者源包成员：{source_member}")
        payload = extracted.read(MAX_SOURCE_MEMBER_BYTES + 1)
        if len(payload) > MAX_SOURCE_MEMBER_BYTES:
            raise RuntimeError(
                f"作者源包成员 {source_member} 解压后超过上限 "
                f"{MAX_SOURCE_MEMBER_BYTES} 字节"
            )
        return payload


def _download_figure_payload(source_url, source_member=None, archive_cache=None):
    if source_member:
        cache = archive_cache if archive_cache is not None else {}
        archive_payload = cache.get(source_url)
        if archive_payload is None:
            result = subprocess.run(
                [
                    "curl", "-sSfL", "--max-filesize",
                    str(MAX_SOURCE_ARCHIVE_BYTES), source_url,
                ],
                capture_output=True,
                timeout=60,
            )
            if result.returncode != 0:
                raise RuntimeError(f"作者源包 HTTP 请求失败：{source_url}")
            archive_payload = result.stdout
            if len(archive_payload) > MAX_SOURCE_ARCHIVE_BYTES:
                raise RuntimeError(
                    f"作者源包超过上限 {MAX_SOURCE_ARCHIVE_BYTES} 字节：{source_url}"
                )
            cache[source_url] = archive_payload
        return _source_archive_member(archive_payload, source_member)
    result = subprocess.run(
        [
            "curl", "-sSfL", "--max-filesize",
            str(MAX_FIGURE_RESPONSE_BYTES), source_url,
        ],
        capture_output=True,
        timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(f"论文图片 HTTP 请求失败：{source_url}")
    if len(result.stdout) > MAX_FIGURE_RESPONSE_BYTES:
        raise RuntimeError(
            f"论文图片超过上限 {MAX_FIGURE_RESPONSE_BYTES} 字节：{source_url}"
        )
    return result.stdout


def _figure_source_label(figure):
    source_member = figure.get("source_member") if isinstance(figure, dict) else None
    if source_member:
        return f"作者源包：{source_member}"
    return "论文原图"


def _finish_figure_extraction(cache_file, figures, candidate_count, download_failures, pid):
    """只在完整有效 HTML 已确认无合格图时写负缓存。"""
    if download_failures:
        raise RuntimeError(
            f"figure download incomplete for {pid}; "
            f"failed candidates: {download_failures}/{candidate_count}"
        )
    if figures:
        _write_figure_json(cache_file, figures)
        return figures
    _write_figure_json(cache_file, [])
    return []


def _write_figure_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def _figure_negative_cache_fresh(cache_file):
    """无图论文的负缓存是否仍在有效期内（文件存在且内容为 []）。"""
    if not cache_file.exists():
        return False
    try:
        if cache_file.stat().st_mtime < time.time() - FIGURE_NEGATIVE_CACHE_TTL:
            return False
        return json.loads(cache_file.read_text(encoding="utf-8")) == []
    except (OSError, json.JSONDecodeError, ValueError):
        return False


def _figure_cache_problem(cache_file):
    """检查图片缓存是否可用，返回需要重建的原因（可用时为空字符串）。"""
    if not cache_file.exists():
        return "missing"
    try:
        figures = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "unreadable"
    if not isinstance(figures, list):
        return "invalid_format"
    if not figures:
        # 无图论文：负缓存有效期内不重复抓取 arXiv，过期后再试。
        return "" if _figure_negative_cache_fresh(cache_file) else "empty"
    for fig in figures:
        if not isinstance(fig, dict):
            return "invalid_entry"
        src = fig.get("src")
        if src and not (WORKSPACE / src).is_file():
            return "originals_missing"
    return ""


def _restore_figure_originals(cache_file):
    """原图丢失时按普通 URL 或作者源包成员恢复，避免整篇重新提取。"""
    try:
        figures = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0, 0
    restored = 0
    failed = 0
    archive_cache = {}
    for fig in figures:
        src = fig.get("src") if isinstance(fig, dict) else None
        if not src or (WORKSPACE / src).is_file():
            continue
        source_url = fig.get("source_url")
        if not source_url:
            failed += 1
            continue
        try:
            payload = _download_figure_payload(
                source_url,
                fig.get("source_member"),
                archive_cache,
            )
            _decode_figure_payload(payload)
        except Exception:
            failed += 1
            continue
        original_path = WORKSPACE / src
        original_path.parent.mkdir(parents=True, exist_ok=True)
        original_path.write_bytes(payload)
        restored += 1
    return restored, failed


def _figure_analysis_missing(analysis_file):
    """判断相关性分析结果是否缺失或为空，空分析同样需要重建。"""
    if not analysis_file.exists():
        return True
    try:
        analysis = json.loads(analysis_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True
    return not isinstance(analysis, dict) or not analysis


def _extract_figures_for_paper(pid, papers_map, force=False):
    """从 arXiv HTML 页面提取论文原图，并保留分析用缩略图。"""
    clean_id = re.sub(r"v\d+$", "", pid)
    if pid.startswith("biorxiv:"):
        clean_id = pid.replace("biorxiv:", "").split("/")[-1]

    # 检查缓存
    cache_file = FIGURES_DIR / f"{clean_id}.json"
    if cache_file.exists() and not force and not _figure_cache_problem(cache_file):
        return json.loads(cache_file.read_text(encoding="utf-8"))

    # 从 arXiv HTML 页面获取图片
    html_url = f"https://arxiv.org/html/{pid}"
    # 区分两类失败：arXiv 确认该论文没有 HTML 转换结果（负缓存有效），
    # 与网络瞬时失败（不写负缓存，下次构建重新抓取）。
    no_html = False
    fetch_failed = False
    try:
        result = subprocess.run(
            ["curl", "-sSfL", html_url],
            capture_output=True, text=True, timeout=30
        )
        if result.returncode != 0:
            # 非零退出同时覆盖网络异常与 HTTP 错误状态码；
            # 用 stderr 里的状态码痕迹判断是否为 404（确认无 HTML）。
            fetch_failed = True
            if result.stderr and result.stderr.strip().endswith(": 404") or " 404 " in (result.stderr or ""):
                no_html = True
        html = result.stdout

        # arXiv 明确返回"没有 HTML 转换"的错误页面
        if not fetch_failed and ("No HTML for" in html or "HTML is not available" in html):
            print(f"  [WARN] No HTML available for {pid}")
            fetch_failed = True
            no_html = True
    except Exception as exc:
        print(f"  [WARN] figure fetch error for {pid}: {type(exc).__name__}: {exc}")
        fetch_failed = True

    if fetch_failed:
        if no_html:
            # 确认无 HTML：写负缓存，7 天内不再重复请求。
            _write_figure_json(cache_file, [])
            return []
        raise RuntimeError(f"figure HTML request failed for {pid}; cache unchanged")

    candidates = _figure_candidates(pid, html_url, html)
    if not candidates:
        _write_figure_json(cache_file, [])
        return []

    figures = []
    download_failures = 0
    archive_cache = {}
    for candidate in candidates:
        if len(figures) >= MAX_FIGURES_PER_PAPER:
            break
        source_url = candidate["source_url"]
        source_member = candidate.get("source_member")
        rel_path = candidate["rel_path"]
        seq_num = candidate["sequence"]
        try:
            img_bytes = _download_figure_payload(
                source_url,
                source_member,
                archive_cache,
            )
            image_format, width, height = _decode_figure_payload(img_bytes)
            if not _figure_dimensions_eligible(width, height):
                continue
            with Image.open(io.BytesIO(img_bytes)) as loaded:
                loaded.load()
                img = loaded.convert("RGB") if loaded.mode in ("RGBA", "P") else loaded.copy()

            extension = _safe_figure_extension(rel_path, image_format)
            figure_number = len(figures) + 1
            original_name = f"{clean_id}_{figure_number}{extension}"
            original_path = ORIGINAL_FIGURES_DIR / original_name
            ORIGINAL_FIGURES_DIR.mkdir(parents=True, exist_ok=True)
            original_path.write_bytes(img_bytes)

            preview = img.copy()
            if preview.width > MAX_FIGURE_WIDTH:
                ratio = MAX_FIGURE_WIDTH / preview.width
                new_size = (MAX_FIGURE_WIDTH, int(preview.height * ratio))
                preview = preview.resize(new_size, Image.LANCZOS)

            buf = io.BytesIO()
            preview.save(buf, format="JPEG", quality=75, optimize=True)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            # 页面展示用的小尺寸预览文件：避免 10MB 级原图直接进入列表页。
            preview_path = FIGURES_DIR / "previews" / f"{clean_id}_{figure_number}.jpg"
            preview_path.parent.mkdir(parents=True, exist_ok=True)
            preview_path.write_bytes(buf.getvalue())
            figure = {
                "data": b64,
                "src": original_path.relative_to(WORKSPACE).as_posix(),
                "preview_src": preview_path.relative_to(WORKSPACE).as_posix(),
                "source_url": source_url,
                "page": seq_num,
                "width": width,
                "height": height,
            }
            if source_member:
                figure["source_member"] = source_member
            figures.append(figure)
        except Exception as exc:
            print(
                f"  [WARN] figure download failed for {pid} #{seq_num}: "
                f"{type(exc).__name__}: {exc}"
            )
            if source_member:
                raise RuntimeError(
                    f"作者源包图片读取失败 {pid} #{seq_num}: {type(exc).__name__}: {exc}"
                ) from exc
            download_failures += 1
            continue

    if download_failures:
        print(
            f"  [WARN] {pid} kept {len(figures)} images; "
            f"{download_failures} candidate downloads failed",
            flush=True,
        )
    return _finish_figure_extraction(
        cache_file,
        figures,
        len(candidates),
        download_failures,
        pid,
    )


def _figure_paths(pid):
    clean_id = re.sub(r"v\d+$", "", pid)
    if pid.startswith("biorxiv:"):
        clean_id = pid.replace("biorxiv:", "").split("/")[-1]
    return (
        clean_id,
        FIGURES_DIR / f"{clean_id}.json",
        FIGURES_DIR / f"{clean_id}_analysis.json",
    )


def _extract_figure_task(paper, papers_map, force):
    pid = paper["arxiv_id"]
    clean_id, cache_file, _ = _figure_paths(pid)
    problem = _figure_cache_problem(cache_file)
    if problem == "originals_missing":
        restored, failed = _restore_figure_originals(cache_file)
        print(
            f"  Restored figure originals: {clean_id} "
            f"(restored {restored}, failed {failed})",
            flush=True,
        )
        problem = _figure_cache_problem(cache_file)
    if not force and not problem:
        return False
    figures = _extract_figures_for_paper(pid, papers_map, force=True)
    return bool(figures)


def _analyze_figure_task(paper):
    pid = paper["arxiv_id"]
    _, cache_file, analysis_file = _figure_paths(pid)
    if not cache_file.exists() or not _figure_analysis_missing(analysis_file):
        return False
    figures = json.loads(cache_file.read_text(encoding="utf-8"))
    if not figures:
        return False
    filtered = _filter_figures_by_relevance(figures, paper.get("title", ""), pid)
    _write_figure_json(cache_file, filtered)
    return True


def extract_all_figures(papers, force=False):
    """提取论文 HTML 原图，并以有界并发完成逐篇相关性分析。"""
    papers_map = {p.get("arxiv_id", ""): p for p in papers}
    extraction_tasks = []
    for paper in papers:
        pid = paper.get("arxiv_id", "")
        if not pid:
            continue
        _, cache_file, _ = _figure_paths(pid)
        if force or _figure_cache_problem(cache_file):
            extraction_tasks.append(paper)

    failures = []
    extracted = 0
    fetch_workers = min(FIGURE_FETCH_WORKERS, len(extraction_tasks)) if extraction_tasks else 0
    print(
        f"  Figure extraction queue: {len(extraction_tasks)} papers, {fetch_workers} workers",
        flush=True,
    )
    if extraction_tasks:
        with ThreadPoolExecutor(max_workers=fetch_workers) as pool:
            futures = {
                pool.submit(_extract_figure_task, paper, papers_map, force): paper
                for paper in extraction_tasks
            }
            for completed, future in enumerate(as_completed(futures), 1):
                paper = futures[future]
                pid = paper["arxiv_id"]
                try:
                    extracted += int(future.result())
                    print(
                        f"  [figure fetch {completed}/{len(extraction_tasks)}] {pid}",
                        flush=True,
                    )
                except Exception as exc:
                    message = f"{type(exc).__name__}: {exc}"
                    failures.append({"stage": "figure_fetch", "paper_id": pid, "error": message})
                    print(f"  [WARN] figure fetch failed for {pid}: {message}", flush=True)

    analysis_tasks = []
    for paper in papers:
        pid = paper.get("arxiv_id", "")
        if not pid:
            continue
        _, cache_file, analysis_file = _figure_paths(pid)
        if not cache_file.exists() or not _figure_analysis_missing(analysis_file):
            continue
        try:
            figures = json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            failures.append({
                "stage": "figure_analysis",
                "paper_id": pid,
                "error": f"{type(exc).__name__}: {exc}",
            })
            continue
        if figures:
            analysis_tasks.append(paper)

    analyzed = 0
    analysis_workers = min(FIGURE_ANALYSIS_WORKERS, len(analysis_tasks)) if analysis_tasks else 0
    print(
        f"  Figure analysis queue: {len(analysis_tasks)} papers, {analysis_workers} workers",
        flush=True,
    )
    if analysis_tasks:
        with ThreadPoolExecutor(max_workers=analysis_workers) as pool:
            futures = {pool.submit(_analyze_figure_task, paper): paper for paper in analysis_tasks}
            for completed, future in enumerate(as_completed(futures), 1):
                paper = futures[future]
                pid = paper["arxiv_id"]
                try:
                    analyzed += int(future.result())
                    print(
                        f"  [figure analysis {completed}/{len(analysis_tasks)}] {pid}",
                        flush=True,
                    )
                except Exception as exc:
                    message = f"{type(exc).__name__}: {exc}"
                    failures.append({"stage": "figure_analysis", "paper_id": pid, "error": message})
                    print(f"  [WARN] figure analysis failed for {pid}: {message}", flush=True)

    print(
        f"  Extracted: {extracted}, Analyzed: {analyzed}, Failed: {len(failures)} papers",
        flush=True,
    )
    return failures


def _analyze_image(b64_data, paper_title):
    """用 Qwen3.6 多模态模型分析图片，返回 (is_relevant, caption)。"""
    import requests
    prompt_text = (
        "你是一位细胞生物学AI研究员。请分析这张来自论文的图片。\n"
        f"论文标题：{paper_title}\n\n"
        "判断这张图是否是论文的核心图示（架构图、实验结果、方法流程图、对比图、数据可视化等），"
        "还是无关紧要的图片（logo、装饰图、小图标、纯文本截图等）。\n\n"
        "请返回 JSON 格式（不要包含其他内容）：\n"
        '{"relevant": true/false, "score": 0-10, "caption": "简短中文描述"}'
    )
    try:
        resp = requests.post(
            f"{IMAGE_LLM_BASE}/chat/completions",
            json={
                "model": IMAGE_LLM_MODEL,
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt_text},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_data}"}}
                    ]
                }],
                "max_tokens": 4096,
                "temperature": 0.1,
            },
            timeout=120,
        )
        resp.raise_for_status()
        text = resp.json()["choices"][0]["message"]["content"].strip()
        # Parse JSON from response
        import re
        json_match = re.search(r'\{[^}]+\}', text, re.DOTALL)
        if json_match:
            result = json.loads(json_match.group())
            return result.get("relevant", False), result.get("score", 0), result.get("caption", "")
        # Fallback: if LLM says relevant in text
        return "relevant" in text.lower() or "true" in text.lower(), 5, text[:50]
    except Exception as e:
        # 分析失败必须显式上抛，由调用方决定是否重试；
        # 绝不允许把失败默认成"相关"并写入缓存。
        raise RuntimeError(f"image analysis failed: {type(e).__name__}: {e}") from e


def _filter_figures_by_relevance(figures, paper_title, pid):
    """用多模态 LLM 过滤不相关图片，只保留核心图示"""
    if not figures:
        return figures

    clean_id = re.sub(r"v\d+$", "", pid)
    if pid.startswith("biorxiv:"):
        clean_id = pid.replace("biorxiv:", "").split("/")[-1]

    # Check analysis cache
    analysis_file = FIGURES_DIR / f"{clean_id}_analysis.json"
    if not _figure_analysis_missing(analysis_file):
        # extract 阶段已将过滤结果写回缓存文件并调用了本函数，
        # 再次调用时传入的 figures 已是过滤后的子集，
        # 直接返回，保底至少保留 1 张。
        return figures

    # Analyze each image
    analysis = {}
    filtered = []
    failures = 0
    for i, fig in enumerate(figures):
        try:
            is_rel, score, caption = _analyze_image(fig["data"], paper_title)
        except Exception as exc:
            # 单图失败：跳过该图并计入失败；超过半数失败时放弃整篇，
            # 不写任何缓存，下次构建重试。
            print(f"  [WARN] figure {i} analysis failed: {exc}")
            failures += 1
            continue
        analysis[str(i)] = {"relevant": is_rel, "score": score, "caption": caption}
        if is_rel:
            fig["caption"] = caption
            fig["score"] = score
            filtered.append(fig)

    if failures * 2 > len(figures):
        raise RuntimeError(
            f"figure relevance analysis failed for {failures}/{len(figures)} images; "
            "no cache written so the next build can retry"
        )

    # 只有整篇分析成功才写缓存；失败结果不允许固化。
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    analysis_payload = json.dumps(analysis, ensure_ascii=False, indent=2)
    temp_analysis = analysis_file.with_suffix(".tmp")
    temp_analysis.write_text(analysis_payload, encoding="utf-8")
    temp_analysis.replace(analysis_file)

    # Always keep at least 1 image
    if not filtered and figures:
        fig = figures[0]
        fig["caption"] = ""
        fig["score"] = 5
        filtered = [fig]

    return filtered


def _load_figures_filtered(pid):
    """加载缓存图片并应用分析过滤"""
    clean_id = re.sub(r"v\d+$", "", pid)
    if pid.startswith("biorxiv:"):
        clean_id = pid.replace("biorxiv:", "").split("/")[-1]
    cache_file = FIGURES_DIR / f"{clean_id}.json"
    analysis_file = FIGURES_DIR / f"{clean_id}_analysis.json"

    figures = []
    if cache_file.exists():
        try:
            figures = json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []

    if analysis_file.exists():
        # extract 阶段已将过滤结果（含兜底）写回 cache_file，
        # 缓存中的下标与 analysis 的原始下标不再对应，
        # 直接返回缓存内容，保底至少保留 1 张。
        return figures if figures else []
    return figures


def _ensure_preview(fig):
    """确保图片有页面展示用的小尺寸预览文件；旧缓存首次渲染时按需生成。"""
    src = fig.get("src")
    if not src:
        return None
    preview_rel = fig.get("preview_src")
    if preview_rel and (WORKSPACE / preview_rel).is_file():
        return preview_rel
    original = WORKSPACE / src
    if not original.is_file():
        return None
    name = Path(src).stem + ".jpg"
    preview_path = FIGURES_DIR / "previews" / name
    if not preview_path.is_file():
        try:
            with Image.open(original) as img:
                preview = img.convert("RGB")
                if preview.width > MAX_FIGURE_WIDTH:
                    ratio = MAX_FIGURE_WIDTH / preview.width
                    preview = preview.resize(
                        (MAX_FIGURE_WIDTH, max(1, int(preview.height * ratio))), Image.LANCZOS
                    )
                preview_path.parent.mkdir(parents=True, exist_ok=True)
                temp_preview = preview_path.with_suffix(".tmp")
                preview.save(temp_preview, format="JPEG", quality=75, optimize=True)
                temp_preview.replace(preview_path)
        except Exception as exc:
            print(f"  [WARN] preview generation failed for {src}: {type(exc).__name__}: {exc}")
            return None
    fig["preview_src"] = preview_path.relative_to(WORKSPACE).as_posix()
    return fig["preview_src"]


def _load_figures(pid):
    """加载已缓存的图片"""
    clean_id = re.sub(r"v\d+$", "", pid)
    if pid.startswith("biorxiv:"):
        clean_id = pid.replace("biorxiv:", "").split("/")[-1]
    cache_file = FIGURES_DIR / f"{clean_id}.json"
    if cache_file.exists():
        try:
            return json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return []


# ============================================================
# HTML Generation
# ============================================================
def _esc(text):
    return html_mod.escape(str(text)) if text else ""


def _render_code_report(entry):
    """Render a structured report cache entry using escaped, compact HTML."""
    if (
        not isinstance(entry, dict)
        or not entry.get("summary")
        or entry.get("version", 0) < CODE_REPORT_VERSION
    ):
        return ""
    confidence = entry.get("confidence")
    if not isinstance(confidence, (int, float)) or confidence < 0.65:
        return ""
    parts = []
    summary = render_prose(entry.get("summary", ""), code=True)
    parts.append('<p class="repo-scope-note">仅依据源码静态分析；未运行代码，未验证论文指标。</p>')
    parts.append(f'<div class="ri"><span class="rl">📝 静态审阅:</span> {summary}</div>')

    kind_labels = {
        "implementation": "实现型仓库",
        "partial": "部分实现",
        "placeholder": "占位仓库/未公开实现",
        "third_party": "第三方仓库",
        "unknown": "无法确认",
    }
    readiness_labels = {
        "ready": "静态证据较完整（仍未运行验证）",
        "needs_fixes": "需要修复后尝试",
        "blocked": "存在复现阻碍",
        "placeholder": "代码未公开",
        "unknown": "无法确认",
    }
    kind = kind_labels.get(entry.get("repository_kind"), "无法确认")
    readiness = readiness_labels.get(entry.get("reproduction_readiness"), "无法确认")
    confidence_text = f" · 模型自评置信度 {float(confidence):.0%}" if isinstance(confidence, (int, float)) else ""
    parts.append(f'<div class="ri"><span class="rl">📦 仓库判定:</span> {_esc(kind)} · {_esc(readiness)}{confidence_text}</div>')

    if entry.get("architecture"):
        parts.append(f'<div class="ri"><span class="rl">🏗 架构:</span> {render_prose(entry["architecture"], code=True)}</div>')
    if entry.get("call_chain"):
        parts.append(f'<div class="ri"><span class="rl">🔗 调用链:</span> <code class="cc">{_esc(entry["call_chain"])}</code></div>')

    modules = []
    for module in entry.get("core_modules", [])[:8]:
        if not isinstance(module, dict):
            continue
        label = f"{module.get('name', '模块')}：{module.get('role', '')}"
        evidence = module.get("evidence")
        if evidence:
            label += f"（{evidence}）"
        modules.append('<li>' + render_prose(label, code=True) + '</li>')
    if modules:
        parts.append(f'<div class="ri"><span class="rl">🧩 核心模块:</span><ul class="repo-list">{"".join(modules)}</ul></div>')

    if entry.get("reproduction_notes"):
        parts.append(f'<div class="ri"><span class="rl">🔄 运行准备（静态建议）:</span> {render_prose(entry["reproduction_notes"], code=True)}</div>')
    dependencies = [_esc(item) for item in entry.get("dependencies", [])[:10] if item]
    if dependencies:
        parts.append(f'<div class="ri"><span class="rl">🧰 依赖与数据:</span> {"；".join(dependencies)}</div>')

    issue_rows = []
    severity_labels = {"blocker": "阻断", "high": "高", "medium": "中", "low": "低"}
    for issue in entry.get("issues", [])[:6]:
        if not isinstance(issue, dict):
            continue
        severity = severity_labels.get(issue.get("severity"), "中")
        evidence = "、".join(str(item) for item in issue.get("evidence", [])[:3])
        row = f"[{severity}] {issue.get('finding', '')}"
        if evidence:
            row += f"（证据：{evidence}）"
        issue_rows.append('<li>' + render_prose(row, code=True) + '</li>')
    if issue_rows:
        parts.append(f'<div class="ri"><span class="rl">⚠️ 源码发现:</span><ul class="repo-list">{"".join(issue_rows)}</ul></div>')

    limitations = ['<li>' + render_prose(item, code=True) + '</li>' for item in entry.get("static_limitations", [])[:4] if item]
    if limitations:
        parts.append(f'<div class="ri"><span class="rl">ℹ️ 分析边界:</span><ul class="repo-list">{"".join(limitations)}</ul></div>')
    return "".join(parts)


VERIFIED_REPOSITORY_PROVENANCE = {
    "paper_code_statement",
    "paper_identity_match",
    "manual_verified",
}


def _is_verified_repository(github):
    return bool(
        isinstance(github, dict)
        and github.get("url")
        and github.get("provenance") in VERIFIED_REPOSITORY_PROVENANCE
    )


def _is_code_ready(paper):
    github = paper.get("status", {}).get("github", {})
    return _is_verified_repository(github) and bool(github.get("has_code"))


def _score_text(value):
    return "—" if value in (None, "") else str(value)


def _render_gread_fallback(code_analysis):
    """Render bounded facts when no trustworthy natural-language report exists."""
    coverage = (code_analysis or {}).get("source_coverage") or {}
    if not isinstance(coverage, dict):
        coverage = {}
    if coverage.get("has_implementation") is False:
        return (
            '<div class="ri"><span class="rl">📦 远程静态证据:</span> '
            "当前 HEAD 未检测到实现源码；仓库可能是占位页或仅含文档。</div>"
        )
    code_files = coverage.get("code_file_count_in_tree")
    selected = coverage.get("selected_code_file_count")
    languages = coverage.get("languages_by_extension") or {}
    language_text = "、".join(sorted(str(item) for item in languages))
    facts = []
    if isinstance(code_files, int):
        facts.append(f"目录中识别到 {code_files} 个代码文件")
    if isinstance(selected, int):
        facts.append(f"本轮选读 {selected} 个")
    if language_text:
        facts.append(f"语言：{language_text}")
    if not facts:
        return (
            '<div class="ri"><span class="rl">📦 远程静态证据:</span> '
            "证据覆盖不足，已隐藏未经源码支撑的架构与调用链推断。</div>"
        )
    return (
        '<div class="ri"><span class="rl">📦 远程静态证据:</span> '
        + _esc("；".join(facts))
        + "。代码未执行，尚不能据此确认可复现性。</div>"
    )


def _normalize_status(value):
    if isinstance(value, dict):
        value = value.get("status", "")
    value = str(value or "").lower().strip()
    if value in {"done", "completed", "passed"}:
        return "done"
    if value in {"doing", "in_progress", "running", "processing"}:
        return "running"
    if value in {"error", "failed"}:
        return "failed"
    if value == "blocked":
        return "blocked"
    if value in {"skipped", "not_applicable"}:
        return "skipped"
    return "pending"


def _status_icons(status, has_code=False, summary_ready=False):
    def render(label, state):
        css, text = {
            "done": ("sd", "完成"), "running": ("sp", "处理中"),
            "failed": ("se", "失败"), "blocked": ("se", "受阻"),
            "skipped": ("sn", "已跳过"), "pending": ("sn", "未完成"),
        }[state]
        return f'<span class="{css}">{label}：{text}</span>'

    icons = [render("摘要整理", "done" if summary_ready else "pending"),
             render("全文获取", _normalize_status(status.get("html")))]
    if has_code:
        icons.append(render("代码静态分析", _normalize_status(status.get("code_analysis"))))
    return " ".join(icons)


def collection_day(paper: dict) -> str:
    stamp = paper.get('discovered_at')
    if not stamp:
        return ''
    value = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    if value.tzinfo is not None:
        value = value.astimezone(timezone(timedelta(hours=8)))
    return value.date().isoformat()


def generate_html(papers, translations, generated_at, arxiv_html_status=None, code_summaries=None, evidence_manifest=None):
    papers = build_explainer_index.public_papers(papers)
    evidence_manifest = evidence_manifest or {}
    assets = WORKSPACE / "web"
    copilot_css = (assets / "copilot.css").read_text(encoding="utf-8")
    copilot_html = (assets / "copilot.html").read_text(encoding="utf-8")
    copilot_js = (assets / "copilot.js").read_text(encoding="utf-8")
    paper_list_js = (assets / "paper-list.js").read_text(encoding="utf-8")
    paper_list_css = (assets / "paper-list.css").read_text(encoding="utf-8")
    theme_js = (assets / "theme.js").read_text(encoding="utf-8")
    theme_css = (assets / "theme.css").read_text(encoding="utf-8")
    arxiv_html_status = arxiv_html_status or {}
    code_summaries = code_summaries or {}
    explainer_pages_dir = WORKSPACE / "explainers"
    available_pages = {path.stem for path in explainer_pages_dir.glob('*.html') if path.is_file()}
    papers_sorted = sorted(papers, key=lambda p: p.get("published_date", ""), reverse=True)
    collected = Counter(day for p in papers if (day := collection_day(p)))
    latest_day = max(collected, default='')
    latest_note = f'最近收录：{latest_day}，共 {collected[latest_day]} 篇 · ' if latest_day else ''

    total = len(papers)
    has_code = 0
    has_html = 0
    has_figs = 0
    has_jev_high = 0
    has_explainer = 0

    for p in papers:
        if _is_code_ready(p):
            has_code += 1
        if _normalize_status(p.get("status", {}).get("html")) == "done":
            has_html += 1
        if float(p.get("jev_evaluation", {}).get("composite_priority") or 0) >= 5.5:
            has_jev_high += 1
        if explainer_key(p) in available_pages:
            has_explainer += 1

    # 按年月统计（用于侧栏年月筛选下拉）
    month_counts = {}
    for p in papers:
        ym = (p.get("published_date") or "")[:7]
        if len(ym) in (4, 7):
            month_counts[ym] = month_counts.get(ym, 0) + 1
    month_options = '<option value="all">全部年月</option>' + "".join(
        f'<option value="{ym}">{ym[:4]}年{ym[5:] + "月" if len(ym) == 7 else "（月份未知）"} ({cnt})</option>'
        for ym, cnt in sorted(month_counts.items(), reverse=True)
    )


    # Build cards
    cards = []
    js_papers = []
    for p in papers_sorted:
        pid = p.get("arxiv_id") or p["paper_id"]
        publication = p.get("publication", {})
        external = not p.get("arxiv_id")

        trans = translations.get(pid, {})
        title_en = title_text(p.get("title") or "Untitled")
        title_zh = title_text(trans.get("title_zh") or publication.get("application") or title_en)
        abstract = p.get("abstract") or p.get("abstract_summary") or ""
        abstract_zh = render_prose(trans.get("abstract_zh") or abstract)
        abstract_en = render_prose(abstract)
        if external:
            abstract_zh = _esc(' · '.join(filter(None, [publication['venue'], publication['date_basis']])))
            if publication.get('project_url'):
                abstract_zh += f' · <a href="{_esc(publication["project_url"])}" target="_blank" rel="noopener">项目代码</a>'
            if not abstract:
                abstract_en = '暂无摘要，请查看原文。'
        key_points = trans.get("key_points_zh", "")
        key_points_html = _esc(key_points).replace("\n", "<br>") if key_points else ""

        date = p.get("published_date", "")
        date_label = ('发布' if publication.get('type') == '预印本' else '发表') if external else '首次提交'
        received = collection_day(p)
        collection_html = f'<span>收录 {received}</span>' if received else ''
        authors = p.get("authors", "")
        if isinstance(authors, list):
            authors = ", ".join(authors[:5]) + ("..." if len(authors) > 5 else "")
        authors = _esc(title_text(authors)[:200]) if authors else ""

        r_score = p.get("research_score")
        e_score = p.get("engineering_score")
        priority = p.get("priority")
        bonus = p.get("bonus", [])
        task_types = p.get("task_type", [])
        if publication and not external:
            tasks = task_types if isinstance(task_types, list) else [task_types]
            task_types = list(dict.fromkeys([*tasks, publication['topic']]))

        gh = p.get("status", {}).get("github", {})
        if not isinstance(gh, dict):
            gh = {}
        repository_verified = _is_verified_repository(gh)
        has_code_flag = _is_code_ready(p)
        github_url = gh.get("url", "") if repository_verified else ""
        framework = gh.get("framework", "")

        # code_analysis info
        ca = p.get("code_analysis") or p.get("code_analysis_result", {})
        if not isinstance(ca, dict):
            ca = {}
        is_gread_analysis = ca.get("source") == "gread" or gh.get("analysis_source") == "gread"
        ca_arch = _esc(ca.get("architecture", ""))
        ca_chain = _esc(ca.get("call_chain", ""))
        ca_classes = ca.get("core_classes", [])
        ca_quality = ca.get("code_quality", {})
        if not isinstance(ca_quality, dict):
            ca_quality = {}
        ca_repro = _esc(ca.get("reproduction_readiness", ""))

        status_html = '' if external else _status_icons(p.get("status", {}), has_code_flag, bool(trans.get("abstract_zh") or key_points))
        teaser_text = " ".join((key_points or trans.get("abstract_zh") or publication.get('venue') or abstract).split())
        teaser_text = re.sub(r"^1[.、]\s*问题与价值[：:]\s*", "", teaser_text)
        teaser = _esc((teaser_text.split("。", 1)[0] + "。" if "。" in teaser_text else teaser_text)[:180])

        # Link
        clean_id = re.sub(r"v\d+$", "", pid).replace("biorxiv:", "")
        if external:
            link = publication['url']
            link_kind = '出版页面'
        elif pid.startswith("biorxiv:"):
            link = f"https://doi.org/{clean_id}"
            link_kind = "论文页面"
        elif (
            arxiv_html_status.get(clean_id) is False
            or (
                clean_id not in arxiv_html_status
                and _normalize_status(p.get("status", {}).get("html")) == "failed"
            )
        ):
            link = f"https://arxiv.org/pdf/{clean_id}"
            link_kind = "PDF"
        else:
            link = f"https://arxiv.org/html/{clean_id}"
            link_kind = "HTML"

        # Tags
        tags = ""
        for t in (task_types if isinstance(task_types, list) else [task_types]):
            if t:
                tags += f'<span class="tag">{_esc(t)}</span>'
        for b in (bonus if isinstance(bonus, list) else []):
            tags += f'<span class="tag tb">+{_esc(b)}</span>'

        # Jev System One evaluation parsing
        jev = p.get("jev_evaluation") or {}
        jev_badge_html = ""
        jev_review_html = ""
        jev_score = 0.0
        card_jev_attr = ""
        paradigm_zh = ""
        if isinstance(jev, dict) and (jev.get("composite_priority") is not None or jev.get("scores")):
            scores = jev.get("scores") or {}
            confidences = jev.get("confidences") or {}
            sufficiency = jev.get("evidence_sufficiency") or {}

            comp_score = jev.get("composite_priority")
            prelim_score = jev.get("abstract_preliminary_score")
            paradigm_zh = _esc(jev.get("paradigm_label_zh") or "")
            model_name = _esc(jev.get("model") or "jev-1.14.0")
            code_st = _esc(jev.get("code_status") or "未提供代码")

            # Badge display: composite score if all 4 dims available, otherwise preliminary or unrated
            card_jev_attr = ""
            if comp_score is not None:
                jev_score = float(comp_score)
                card_jev_attr = f"{jev_score:.2f}"
                level_cls = "jev-gold" if jev_score >= 6.0 else "jev-blue" if jev_score >= 5.0 else "jev-gray"
                jev_badge_html = f'''<div class="jev-pill {level_cls}" title="四维证据充分 · 综合得分: {jev_score}/10 · 核心机制: {paradigm_zh}">
  <span class="jev-spark">⚡</span>
  <span>{jev_score}</span>
</div>'''
            elif prelim_score is not None:
                prelim_val = float(prelim_score)
                jev_badge_html = f'''<div class="jev-pill jev-gray" title="部分证据不足 · 摘要初评参考: {prelim_val}/10">
  <span class="jev-spark">⚡</span>
  <span>初评 {prelim_val}</span>
</div>'''
            else:
                jev_badge_html = '''<div class="jev-pill jev-gray" title="核心证据不足 · 未评分">
  <span class="jev-spark">⚡</span>
  <span>未评分</span>
</div>'''

            if paradigm_zh:
                tags += f'<span class="tag tag-paradigm">🧬 {paradigm_zh}</span>'

            def render_radar_row(dimension, label, fill_class):
                val = scores.get(dimension)
                if not sufficiency.get(dimension, True) or val is None:
                    return f'''<div class="jev-row unrated">
        <span class="jev-lbl">{label}</span>
        <div class="jev-track"><div class="jev-fill null"></div></div>
        <span class="jev-val muted">未评分 (证据不足)</span>
      </div>'''
                fill_w = min(100, max(0, round(val * 10, 1)))
                conf = confidences.get(dimension)
                conf_str = f" · 置信度: {conf}" if conf is not None else ""
                conf_disagree = ' <span class="conf-tip" title="模型对评分等级存在分歧">⚠️ 分歧度高</span>' if (conf is not None and conf < 0.5) else ""
                return f'''<div class="jev-row" title="得分: {val}/10{conf_str}">
        <span class="jev-lbl">{label}{conf_disagree}</span>
        <div class="jev-track"><div class="jev-fill {fill_class}" style="width: {fill_w}%;"></div></div>
        <span class="jev-val">{val}</span>
      </div>'''

            row_nov = render_radar_row("methodological_novelty", "💡 方法新颖性", "nov")
            row_sou = render_radar_row("technical_soundness", "🛡️ 技术严谨性", "sou")
            row_uti = render_radar_row("biological_utility", "🔬 生物学实用价值", "uti")
            row_rep = render_radar_row("reproducibility_readiness", "📦 可复现性", "rep")

            # Status description
            evidence_status_desc = "全部证据充分" if comp_score is not None else "部分证据不足，综合分未生成"

            jev_review_html = f'''<div class="sec jev-sec">
  <div class="sec-h">⚡ 审稿四维决策评估 (证据状态：{evidence_status_desc})</div>
  <div class="jev-panel">
    <div class="jev-grid">
      {row_nov}
      {row_sou}
      {row_uti}
      {row_rep}
    </div>
    <div class="jev-foot">
      <span>代码状态：<strong>{code_st}</strong></span>
      <span>核心范式：<strong>{paradigm_zh}</strong></span>
      <span>综合分：<strong>{f"{comp_score} / 10" if comp_score is not None else "未评分"}</strong></span>
      <span class="jev-model">评分模型 <code>{model_name}</code></span>
    </div>
  </div>
</div>'''

        code_html = ""
        if has_code_flag and github_url:
            code_html = f'<a href="{_esc(github_url)}" target="_blank" class="cb" onclick="event.stopPropagation()">💻 GitHub</a>'
        elif has_code_flag:
            code_html = '<span class="cb">💻 Code</span>'
        # Figures (filtered by multimodal LLM) — collapsible
        figures = [] if external else _load_figures_filtered(pid)
        figs_html = ""
        if figures:
            has_figs += 1
            imgs = ""
            for fig in figures:
                caption = fig.get("caption", "")
                source_url = fig.get("source_url")
                source_html = ""
                if source_url:
                    source_html = (
                        f'<a class="fig-source" href="{_esc(source_url)}" target="_blank" '
                        f'rel="noopener" onclick="event.stopPropagation()">'
                        f'{_esc(_figure_source_label(fig))}</a>'
                    )
                detail_parts = [part for part in (_esc(caption) if caption else "", source_html) if part]
                caption_html = (
                    f'<div class="fig-cap">{" · ".join(detail_parts)}</div>'
                    if detail_parts else ""
                )
                preview_src = _ensure_preview(fig)
                full_src = fig.get("src")
                if full_src and not (WORKSPACE / full_src).is_file():
                    full_src = None
                if preview_src and not (WORKSPACE / preview_src).is_file():
                    preview_src = None
                if not preview_src and full_src:
                    # 预览生成失败时退回原图，保证老条目不坏图。
                    preview_src = full_src
                if preview_src:
                    image_src = _esc(preview_src)
                else:
                    # 原图与预览都丢失时退回缓存里的 base64 预览。
                    image_src = f'data:image/jpeg;base64,{fig["data"]}'
                    full_src = None
                full_attr = f' data-full="{_esc(full_src)}"' if full_src else ''
                imgs += f'<div class="fig-item"><img src="{image_src}"{full_attr} class="fig-img" loading="lazy" decoding="async" onclick="openModal(this)" />{caption_html}</div>'
            figs_html = f'''<details class="sec fig-sec">
  <summary class="sec-h">📊 论文关键图示 ({len(figures)} 张)</summary>
  <div class="fig-grid">{imgs}</div>
</details>'''

        # Key points section — always visible
        kp_html = ""
        if key_points_html:
            kp_html = f'<div class="kp"><div class="kp-label">💡 核心要点</div><div class="kp-content">{key_points_html}</div></div>'

        # Repo / Code Analysis section — collapsible
        repo_html = ""
        code_summary = ""
        code_report_html = ""
        cs_entry = {}
        if github_url and (ca_arch or ca_chain or ca_classes or github_url):
            parts = []
            if github_url:
                parts.append(f'<div class="ri"><span class="rl">🔗 GitHub:</span> <a href="{_esc(github_url)}" target="_blank" class="rlink" onclick="event.stopPropagation()">{_esc(github_url)}</a></div>')
            if is_gread_analysis:
                parts.append('<div class="ri"><span class="rl">🌐 分析来源:</span> gread 远程仓库分析</div>')
            # 结构化中文静态报告优先；旧缓存仍兼容 summary 字段。
            cs_entry = code_summaries.get(pid, {})
            report_bound, report_binding_reason = code_report_binding(
                cs_entry, github_url, ca.get("repository_url")
            )
            if isinstance(cs_entry, dict) and report_bound:
                code_summary = cs_entry.get("summary", "")
                code_report_html = _render_code_report(cs_entry)
            if code_report_html:
                parts.append(code_report_html)
            elif report_binding_reason in (
                "no_source_evidence",
                "source_evidence_other_repository",
                "report_other_repository",
            ):
                # 论文仓库链接被更正后，旧仓库的分析结论不能继续显示在新链接下面。
                parts.append(
                    '<div class="ri"><span class="rl">📝 静态审阅:</span> '
                    "仓库链接已更正，旧仓库的分析结论已停用，等待按当前仓库重新分析。</div>"
                )
            elif is_gread_analysis:
                parts.append(_render_gread_fallback(ca))
            elif framework:
                parts.append(f'<div class="ri"><span class="rl">🛠 框架:</span> {_esc(framework)}</div>')
            if ca_arch and not code_summary and not is_gread_analysis:
                parts.append(f'<div class="ri"><span class="rl">🏗 架构:</span> {ca_arch}</div>')
            if ca_chain and not is_gread_analysis:
                parts.append(f'<div class="ri"><span class="rl">🔗 调用链:</span> <code class="cc">{ca_chain}</code></div>')
            if ca_classes and isinstance(ca_classes, list) and not is_gread_analysis:
                cls_tags = "".join(f'<span class="ctag">{_esc(c)}</span>' for c in ca_classes[:8])
                parts.append(f'<div class="ri"><span class="rl">🎯 核心类:</span> {cls_tags}</div>')
            cq_parts = []
            if ca_quality.get("tests"):
                cq_parts.append("✅ Tests")
            if ca_quality.get("framework"):
                cq_parts.append(f"🛠 {_esc(ca_quality['framework'])}")
            if ca_quality.get("modularity"):
                cq_parts.append(f"📦 {_esc(ca_quality['modularity'])}")
            if cq_parts and not is_gread_analysis:
                parts.append(f'<div class="ri"><span class="rl">📋 质量:</span> {" · ".join(cq_parts)}</div>')
            if ca_repro and not is_gread_analysis:
                parts.append(f'<div class="ri"><span class="rl">🔄 可复现:</span> {ca_repro}</div>')
            repo_html = f'''<details class="sec repo-sec">
  <summary class="sec-h">💻 代码 & 仓库信息</summary>
  <div class="repo-body">{"".join(parts)}</div>
</details>'''

        # Abstract section — collapsible, default open
        abs_section = f'''<details class="sec abs-sec">
  <summary class="sec-h">📝 摘要</summary>
  <div class="abs-body">
    <div class="azh">{abstract_zh}</div>
    <div class="aen">{abstract_en}</div>
  </div>
</details>'''

        key = explainer_key(p)
        explainer_attr = "1" if key in available_pages else "0"
        explainer_link = ""
        if key in available_pages:
            explainer_link = (
                f'<a class="explainer-link" href="explainers/{_esc(key)}.html" '
                f'title="图解：机制、数字与边界">◫ 图解</a>'
            )

        card = f"""
<div class="card" tabindex="-1" id="paper-{_esc(pid)}" data-paper-id="{_esc(pid)}" data-code="{'1' if has_code_flag else '0'}" data-jev="{card_jev_attr}" data-date="{_esc(date)}" data-explainer="{explainer_attr}">
  <div class="ch">
    <div class="ct">
      <h2 class="tzh">{_esc(title_zh)}</h2>
      <div class="ten">{_esc(title_en)}</div>

    </div>
    <div class="cd">
      <span>{date_label} <span class="date">{_esc(date)}</span></span>
      {collection_html}
      {jev_badge_html}
    </div>
  </div>
  <div class="cm">
    {f'<span class="au">{authors}</span>' if authors else ''}
    {tags}
  </div>
      <div class="paper-ai-actions">
        <button class="ai-read-btn" type="button" onclick="readPaper(this)" aria-label="AI 解读：{_esc(title_en)}">✦ AI 解读</button>
        {explainer_link}
        <label class="paper-select"><input type="checkbox" onchange="togglePaperSelection(this)" aria-label="选择论文：{_esc(title_en)}">加入对比</label>
        {code_html}
        <a href="{_esc(link)}" target="_blank" class="al" title="打开论文原文（{link_kind}）">📎 {_esc(pid)}</a>
      </div>
  <p class="paper-teaser">{teaser}</p>
  <details class="paper-details" ontoggle="hydratePaperDetails(this)">
    <summary>展开论文详情</summary>
    <template><div class="detail">
    <div class="cs">{status_html}</div>
    {jev_review_html}
    {kp_html}
    {repo_html}
    {figs_html}
    {abs_section}
    </div></template>
  </details>
</div>"""
        cards.append(card)

        # Collect data for chatbot
        js_papers.append({
            "id": pid,
            "doi": publication.get('doi', ''),
            "pmid": publication.get('pmid', ''),
            "venue": publication.get('venue', ''),
            "application": publication.get('application', ''),
            "evidence_url": evidence_manifest.get(pid),
            "authors": authors,
            "title_en": title_en,
            "title_zh": title_zh,
            "key_points": key_points.strip() if key_points else "",
            "abstract": abstract,
            "abstract_zh": trans.get("abstract_zh", ""),
            "task_types": task_types if isinstance(task_types, list) else [task_types],
            "published_date": date,
            "collection_date": received,
            "research_score": r_score,
            "engineering_score": e_score,
            "priority": priority,
            "jev_score": jev_score,
            "paradigm": paradigm_zh,
            "has_code": has_code_flag,
            "github_url": github_url,
            "framework": framework,
            "architecture": (
                cs_entry.get("architecture", "")
                if isinstance(cs_entry, dict) and code_report_html
                else ca.get("architecture", "") if not is_gread_analysis else ""
            ),
            "reproduction_readiness": (
                cs_entry.get("reproduction_readiness", "")
                if isinstance(cs_entry, dict) and code_report_html
                else ca.get("reproduction_readiness", "") if not is_gread_analysis else ""
            ),
            "arxiv_url": link
        })

    cards_html = "\n".join(cards)
    js_papers_json = json.dumps(js_papers, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Cell AI Research · 论文索引</title>
<script>{theme_js}</script>
<link rel="stylesheet" href="vendor/katex/katex.min.css">
<script defer src="vendor/katex/katex.min.js"></script>
<script defer src="vendor/katex/auto-render.min.js"></script>
<script defer src="web/paper-math.js"></script>
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Outfit:wght@500;600;700&display=swap');

:root {{
  --bg: #f8fafc;
  --surface: #ffffff;
  --surface-alt: #f1f5f9;
  --border: #e2e8f0;
  --border-h: #cbd5e1;
  --text: #0f172a;
  --text2: #475569;
  --text3: #64748b;
  --accent: #4f46e5;
  --accent-l: #e0e7ff;
  --accent-d: #3730a3;
  --green: #10b981;
  --green-l: #d1fae5;
  --green-d: #065f46;
  --orange: #f97316;
  --orange-l: #ffedd5;
  --orange-d: #9a3412;
  --red: #ef4444;
  --red-l: #fee2e2;
  --red-d: #991b1b;
  --purple: #8b5cf6;
  --purple-l: #ede9fe;
  --purple-d: #5b21b6;

  --ga: #10b981;
  --gb: #3b82f6;
  --gc: #f59e0b;
  --gd: #64748b;

  --radius: 12px;
  --radius-sm: 8px;
  --shadow: 0 1px 3px 0 rgba(0, 0, 0, 0.05), 0 1px 2px -1px rgba(0, 0, 0, 0.05);
  --shadow-h: 0 10px 15px -3px rgba(0, 0, 0, 0.05), 0 4px 6px -4px rgba(0, 0, 0, 0.05);
  --font: 'Inter', system-ui, -apple-system, sans-serif;
  --font-title: 'Outfit', 'Georgia', serif;
  --font-mono: 'JetBrains Mono', 'Fira Code', monospace;
}}

* {{
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}}

.sr-only {{
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}}

body {{
  font-family: var(--font);
  background: var(--bg);
  color: var(--text);
  line-height: 1.5;
  overflow-x: hidden;
}}

/* ===== Layout ===== */
.app-container {{
  display: flex;
  min-height: 100vh;
  position: relative;
}}

/* ===== Sidebar ===== */
.sidebar {{
  width: 320px;
  background: var(--surface);
  border-right: 1px solid var(--border);
  padding: 24px;
  display: flex;
  flex-direction: column;
  gap: 24px;
  position: sticky;
  top: 0;
  height: 100vh;
  height: 100dvh;
  overflow-y: auto;
  flex-shrink: 0;
  transition: width 0.3s cubic-bezier(0.4, 0, 0.2, 1),
              padding 0.3s cubic-bezier(0.4, 0, 0.2, 1),
              opacity 0.2s ease,
              min-width 0.3s cubic-bezier(0.4, 0, 0.2, 1);
}}

.sidebar-header {{
  background: linear-gradient(135deg, var(--accent-d) 0%, var(--accent) 100%);
  padding: 20px;
  border-radius: var(--radius);
  color: #fff;
  box-shadow: 0 4px 12px rgba(79, 70, 229, 0.15);
}}

.sidebar-header h1 {{
  font-family: var(--font-title);
  font-size: 20px;
  font-weight: 700;
  letter-spacing: -0.5px;
}}

.sidebar-header p {{
  font-size: 11px;
  opacity: 0.8;
  margin-top: 4px;
}}

.search-box {{
  width: 100%;
}}

.search-input {{
  width: 100%;
  padding: 10px 16px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--bg);
  font-size: 13px;
  outline: none;
  transition: all 0.2s;
}}

.search-input:focus {{
  border-color: var(--accent);
  background: #fff;
  box-shadow: 0 0 0 3px var(--accent-l);
}}

.filter-group h3,
.stats-panel h3 {{
  font-size: 11px;
  text-transform: uppercase;
  color: var(--text3);
  font-weight: 700;
  margin-bottom: 12px;
  letter-spacing: 0.5px;
}}

.filter-buttons {{
  display: flex;
  flex-direction: column;
  gap: 8px;
}}

.month-filter {{
  margin-top: 10px;
}}

.month-select {{
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  outline: none;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
  width: 100%;
}}

.month-select:hover,
.month-select:focus {{
  border-color: var(--accent);
  color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-l);
}}

.fbtn {{
  padding: 8px 16px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text2);
  font-size: 13px;
  font-weight: 500;
  text-align: left;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
  display: flex;
  justify-content: space-between;
  align-items: center;
}}

.fbtn:hover {{
  border-color: var(--accent);
  color: var(--accent);
  background: var(--bg);
}}

.fbtn.active {{
  background: var(--accent);
  color: #fff;
  border-color: var(--accent);
}}

.stats-panel {{
  display: flex;
  flex-direction: column;
  gap: 16px;
}}

.stat-item {{
  display: flex;
  flex-direction: column;
  gap: 6px;
}}

.stat-label {{
  font-size: 12px;
  color: var(--text2);
  display: flex;
  justify-content: space-between;
}}

.stat-val {{
  font-weight: 700;
  color: var(--text);
}}

.progress-bar {{
  height: 6px;
  width: 100%;
  background: var(--border);
  border-radius: 3px;
  overflow: hidden;
}}

.progress-fill {{
  height: 100%;
  background: var(--accent);
  border-radius: 3px;
  transition: width 0.3s ease;
}}

.sidebar-footer {{
  margin-top: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
  border-top: 1px solid var(--border);
  padding-top: 16px;
}}

.expand-btn {{
  padding: 10px;
  border-radius: var(--radius-sm);
  background: var(--orange-l);
  color: var(--orange-d);
  border: 1px solid rgba(249, 115, 22, 0.2);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s;
  width: 100%;
  text-align: center;
}}

.expand-btn:hover {{
  background: var(--orange);
  color: #fff;
}}

.update-time {{
  font-size: 11px;
  color: var(--text3);
  text-align: center;
}}

/* Sidebar Toggle Button */
.sidebar-toggle {{
  position: fixed;
  left: 320px;
  top: 50%;
  transform: translateY(-50%);
  width: 20px;
  height: 48px;
  background: var(--accent);
  color: #fff;
  border: 1px solid var(--accent-d);
  border-radius: 0 8px 8px 0;
  cursor: pointer;
  z-index: 1001;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1);
  font-size: 12px;
  box-shadow: 2px 0 8px rgba(0, 0, 0, 0.1);
  outline: none;
}}

.sidebar-toggle:hover {{
  background: var(--accent-d);
}}

.app-container.collapsed .sidebar {{
  width: 0;
  min-width: 0;
  padding: 0;
  opacity: 0;
  border-right: none;
  overflow: hidden;
}}

.app-container.collapsed .sidebar-toggle {{
  left: 0;
}}

/* ===== Main Content ===== */
.main-content {{
  flex: 1;
  padding: 24px;
  height: 100vh;
  height: 100dvh;
  overflow-y: auto;
  background: var(--bg);
}}

.cards-flow {{
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-width: 900px;
  margin: 0 auto;
}}

/* ===== Paper Card ===== */
.card {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 24px;
  box-shadow: var(--shadow);
  transition: all 0.2s ease;
  display: flex;
  flex-direction: column;
  gap: 16px;
}}

.card:hover {{
  transform: translateY(-2px);
  box-shadow: var(--shadow-h);
  border-color: var(--border-h);
}}

.card.ga {{ border-left: 5px solid var(--ga); }}
.card.gb {{ border-left: 5px solid var(--gb); }}
.card.gc {{ border-left: 5px solid var(--gc); }}
.card.gd {{ border-left: 5px solid var(--gd); }}

.ch {{
  display: flex;
  gap: 16px;
  align-items: flex-start;
}}

.badge {{
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: var(--radius-sm);
  font-weight: 700;
  font-size: 14px;
  color: #fff;
  flex-shrink: 0;
}}

.badge.ga {{ background: var(--ga); }}
.badge.gb {{ background: var(--gb); }}
.badge.gc {{ background: var(--gc); }}
.badge.gd {{ background: var(--gd); }}

.ct {{
  flex: 1;
  min-width: 0;
}}

.tzh {{
  font-family: var(--font-title);
  font-size: 18px;
  font-weight: 700;
  color: var(--text);
  line-height: 1.35;
}}

.ten {{
  font-size: 13px;
  color: var(--text2);
  margin-top: 4px;
  font-style: italic;
}}

.cd {{
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
  text-align: right;
  flex-shrink: 0;
}}

.cd > span, .collection-info {{
  font-size: 12px;
  color: var(--text3);
  font-weight: 500;
}}

.collection-info {{
  max-width: 900px;
  margin: 0 auto 12px;
  line-height: 1.6;
}}

.pri {{
  font-size: 11px;
  font-weight: 700;
  color: var(--accent);
  background: var(--accent-l);
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  display: inline-block;
  margin-top: 6px;
}}

/* Meta Row */
.cm {{
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12px;
}}

.au {{
  color: var(--text2);
  font-weight: 500;
}}

.sc {{
  color: var(--accent);
  font-weight: 700;
  background: var(--accent-l);
  padding: 1px 6px;
  border-radius: 4px;
}}

.tag {{
  padding: 2px 8px;
  border-radius: 20px;
  background: var(--surface-alt);
  color: var(--text2);
  font-size: 11px;
  border: 1px solid var(--border);
  font-weight: 500;
}}

.tb {{
  background: var(--green-l);
  color: var(--green-d);
  border-color: rgba(16, 185, 129, 0.2);
}}

.cb {{
  padding: 2px 8px;
  border-radius: 20px;
  background: var(--accent-l);
  color: var(--accent-d);
  font-size: 11px;
  text-decoration: none;
  font-weight: 600;
  border: 1px solid rgba(79, 70, 229, 0.15);
}}

.cb.lb {{
  background: var(--orange-l);
  color: var(--orange-d);
  border: 1px solid rgba(249, 115, 22, 0.15);
}}

.al {{
  min-width: 0;
  overflow-wrap: anywhere;
  color: var(--text3);
  text-decoration: none;
  font-size: 11px;
  transition: color 0.15s;
}}

.al:hover {{
  color: var(--accent);
  text-decoration: underline;
}}

.pdf-link {{
  color: var(--red);
  font-weight: 700;
  margin-left: 4px;
}}

.pdf-link:hover {{
  color: var(--red-d);
}}

/* Status Indicators */
.cs {{
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  border-top: 1px solid var(--border);
  padding-top: 12px;
}}

.cs span {{
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 4px;
  background: var(--surface-alt);
  font-weight: 600;
  border: 1px dashed var(--border);
}}

.cs span.sd {{
  background: var(--green-l);
  color: var(--green-d);
  border-color: rgba(16, 185, 129, 0.3);
  border-style: solid;
}}

.cs span.sn {{
  background: #f3f4f6;
  color: #9ca3af;
  border-color: #e5e7eb;
  border-style: solid;
  opacity: 0.72;
}}

.cs span.sp {{
  background: var(--orange-l);
  color: var(--orange-d);
  border-color: rgba(249, 115, 22, 0.3);
  border-style: solid;
  position: relative;
  padding-left: 15px;
}}

.cs span.sp::before {{
  content: "";
  position: absolute;
  left: 6px;
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
  animation: statusPulse 1.4s ease-in-out infinite;
}}

.cs span.se {{
  background: var(--red-l);
  color: var(--red-d);
  border-color: rgba(239, 68, 68, 0.3);
  border-style: solid;
}}

@keyframes statusPulse {{
  0%, 100% {{ opacity: 0.35; transform: scale(0.8); }}
  50% {{ opacity: 1; transform: scale(1.15); }}
}}

.cs span.sn {{
  opacity: 0.4;
}}

/* Detail Sections */
.detail {{
  display: flex;
  flex-direction: column;
  gap: 12px;
}}

.kp {{
  background: #f0fdf4;
  border: 1px solid rgba(16, 185, 129, 0.2);
  border-radius: var(--radius-sm);
  padding: 16px;
}}

.kp-label {{
  font-size: 12px;
  font-weight: 700;
  color: var(--green-d);
  text-transform: uppercase;
  letter-spacing: 0.5px;
  margin-bottom: 6px;
}}

.kp-content {{
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--text);
}}

.sec {{
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  overflow: hidden;
  background: var(--surface);
}}

.sec[open] {{
  border-color: var(--border-h);
}}

.sec-h {{
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text2);
  padding: 12px 16px;
  cursor: pointer;
  background: var(--surface-alt);
  user-select: none;
  list-style: none;
  display: flex;
  align-items: center;
  gap: 8px;
}}

.sec-h:hover {{
  background: var(--border);
}}

.sec-h::-webkit-details-marker {{ display: none; }}
.sec-h::before {{
  content: '▸';
  font-size: 10px;
  color: var(--text3);
  transition: transform 0.2s;
  display: inline-block;
}}

.sec[open] > .sec-h::before {{
  transform: rotate(90deg);
}}

.sec[open] > .sec-h {{
  border-bottom: 1px solid var(--border);
}}

.repo-body, .abs-body, .fig-grid {{
  padding: 16px;
  background: #fff;
}}

.ri {{
  font-size: 12.5px;
  margin-bottom: 8px;
}}

.ri:last-child {{
  margin-bottom: 0;
}}

.rl {{
  font-weight: 600;
  color: var(--text);
}}

.rlink {{
  color: var(--accent);
  text-decoration: none;
}}

.msg-bubble .md-h {{
  font-size: 13px;
  font-weight: 700;
  color: var(--text);
  margin: 10px 0 4px;
}}

.msg-bubble .md-h:first-child {{
  margin-top: 0;
}}

.msg-bubble .md-p {{
  margin: 0 0 6px;
}}

.msg-bubble .md-p:last-child {{
  margin-bottom: 0;
}}

.msg-bubble .md-list {{
  margin: 4px 0 8px;
  padding-left: 20px;
}}

.msg-bubble .md-list li {{
  margin: 2px 0;
}}

.msg-bubble .md-hr {{
  border: none;
  border-top: 1px solid var(--border);
  margin: 10px 0;
}}

.rlink:hover {{
  text-decoration: underline;
}}

.cc {{
  font-family: var(--font-mono);
  background: var(--surface-alt);
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 11.5px;
  color: var(--purple-d);
}}

.ctag {{
  display: inline-block;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--purple-l);
  color: var(--purple-d);
  font-size: 11px;
  font-weight: 600;
  margin-right: 4px;
}}

/* Figures Grid */
.fig-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 16px;
}}

.fig-item {{
  display: flex;
  flex-direction: column;
  gap: 8px;
}}

.fig-img {{
  width: 100%;
  height: 150px;
  object-fit: contain;
  background: var(--bg);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  cursor: zoom-in;
  transition: transform 0.2s ease;
}}

.fig-img:hover {{
  transform: scale(1.02);
  border-color: var(--border-h);
}}

.fig-cap {{
  font-size: 11px;
  color: var(--text2);
  line-height: 1.4;
}}

.azh {{
  font-size: 14px;
  line-height: 1.7;
  color: var(--text);
  margin-bottom: 12px;
}}

.aen {{
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--text3);
  padding-top: 12px;
  border-top: 1px solid var(--border);
}}

/* ===== Modal Gallery ===== */
.modal {{
  display: none;
  position: fixed;
  inset: 0;
  z-index: 1000;
  background: rgba(15, 23, 42, 0.85);
  align-items: center;
  justify-content: center;
  backdrop-filter: blur(8px);
  user-select: none;
}}

.modal.show {{
  display: flex;
}}

.modal-content {{
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  max-width: 90vw;
  max-height: 92vh;
}}

.modal-content img {{
  max-width: 85vw;
  max-height: 75vh;
  object-fit: contain;
  border-radius: var(--radius);
  box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.5);
  cursor: default;
}}

.modal-caption {{
  margin-top: 12px;
  color: #f1f5f9;
  font-size: 13px;
  line-height: 1.5;
  text-align: center;
  max-width: 820px;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.6);
}}

.modal-counter {{
  margin-top: 6px;
  color: #94a3b8;
  font-size: 12px;
  font-weight: 500;
}}

.modal-btn {{
  position: fixed;
  top: 50%;
  transform: translateY(-50%);
  background: rgba(30, 41, 59, 0.75);
  color: #ffffff;
  border: 1px solid rgba(255, 255, 255, 0.2);
  width: 48px;
  height: 48px;
  border-radius: 50%;
  font-size: 20px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: all 0.2s ease;
  z-index: 1010;
}}

.modal-btn:hover {{
  background: rgba(30, 41, 59, 0.95);
  transform: translateY(-50%) scale(1.1);
  border-color: rgba(255, 255, 255, 0.4);
}}

.modal-prev {{
  left: 24px;
}}

.modal-next {{
  right: 24px;
}}

.modal-close {{
  position: fixed;
  top: 20px;
  right: 24px;
  background: rgba(30, 41, 59, 0.75);
  color: #ffffff;
  border: 1px solid rgba(255, 255, 255, 0.2);
  width: 38px;
  height: 38px;
  border-radius: 50%;
  font-size: 18px;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.2s ease;
  z-index: 1010;
}}

.modal-close:hover {{
  background: rgba(30, 41, 59, 0.95);
  transform: scale(1.08);
}}

/* ===== Back to top ===== */
.btt {{
  position: fixed;
  bottom: 24px;
  right: 24px;
  width: 44px;
  height: 44px;
  border-radius: 50%;
  background: var(--accent);
  color: #fff;
  border: none;
  cursor: pointer;
  box-shadow: 0 4px 14px rgba(79, 70, 229, 0.3);
  display: none;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  transition: all 0.2s ease;
  z-index: 99;
}}

.btt:hover {{
  transform: translateY(-2px);
  background: var(--accent-d);
}}

.btt.show {{
  display: flex;
}}

/* ===== Paper quick navigation rail ===== */
.paper-rail {{
  position: fixed;
  top: 72px;
  right: 8px;
  bottom: 84px;
  width: 30px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  align-items: flex-end;
  z-index: 97;
}}

.paper-rail-mark {{
  width: 12px;
  min-height: 2px;
  flex: 0 1 5px;
  padding: 0;
  border: 0;
  border-radius: 2px;
  background: var(--text3);
  opacity: 0.42;
  cursor: pointer;
  transition: width 0.16s ease, opacity 0.16s ease, background 0.16s ease;
  position: relative;
}}

.paper-rail-mark:hover,
.paper-rail-mark:focus-visible {{
  width: 26px;
  opacity: 1;
  background: var(--accent);
  outline: none;
}}

.paper-rail-mark.active {{
  width: 22px;
  opacity: 1;
  background: var(--accent);
}}

.paper-rail-tooltip {{
  position: absolute;
  right: 32px;
  top: 50%;
  transform: translateY(-50%);
  width: max-content;
  max-width: 360px;
  padding: 7px 10px;
  border: 1px solid var(--border);
  border-radius: 7px;
  background: var(--surface);
  color: var(--text);
  box-shadow: var(--shadow-h);
  font-size: 12px;
  line-height: 1.35;
  text-align: left;
  white-space: normal;
  pointer-events: none;
  opacity: 0;
  visibility: hidden;
  transition: opacity 0.14s ease;
}}

.paper-rail-mark:hover .paper-rail-tooltip,
.paper-rail-mark:focus-visible .paper-rail-tooltip {{
  opacity: 1;
  visibility: visible;
}}

/* ===== Chat Drawer ===== */
.chat-trigger {{
  position: fixed;
  bottom: 24px;
  right: 88px;
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: 30px;
  padding: 12px 24px;
  font-weight: 600;
  font-size: 14px;
  cursor: pointer;
  box-shadow: 0 4px 14px rgba(79, 70, 229, 0.3);
  z-index: 998;
  display: flex;
  align-items: center;
  gap: 8px;
  transition: all 0.2s ease;
}}

.chat-trigger:hover {{
  transform: translateY(-2px);
  background: var(--accent-d);
}}

.chat-drawer {{
  position: fixed;
  right: -420px;
  top: 0;
  width: 400px;
  height: 100vh;
  height: 100dvh;
  background: var(--surface);
  box-shadow: -4px 0 24px rgba(0, 0, 0, 0.15);
  z-index: 1002;
  display: flex;
  flex-direction: column;
  transition: right 0.3s cubic-bezier(0.4, 0, 0.2, 1);
  border-left: 1px solid var(--border);
}}

.chat-drawer.open {{
  right: 0;
}}

.chat-header {{
  padding: 20px;
  border-bottom: 1px solid var(--border);
  display: flex;
  justify-content: space-between;
  align-items: center;
  background: var(--surface-alt);
}}

.chat-title h3 {{
  font-size: 15px;
  font-weight: 700;
}}

.chat-subtitle {{
  font-size: 11px;
  color: var(--text3);
}}

.chat-close {{
  background: transparent;
  border: none;
  font-size: 18px;
  cursor: pointer;
  color: var(--text2);
}}

.chat-close:hover {{
  color: var(--text);
}}

.chat-messages {{
  flex: 1;
  overflow-y: auto;
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  background: var(--bg);
}}

.msg {{
  display: flex;
  flex-direction: column;
  max-width: 85%;
}}

.msg.ai {{
  align-self: flex-start;
}}

.msg.user {{
  align-self: flex-end;
}}

.msg-bubble {{
  padding: 12px 16px;
  border-radius: 12px;
  font-size: 13px;
  line-height: 1.5;
}}

.msg.ai .msg-bubble {{
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
  border-top-left-radius: 2px;
}}

.msg.user .msg-bubble {{
  background: var(--accent);
  color: #fff;
  border-top-right-radius: 2px;
}}

.suggestion-chips {{
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 10px;
}}

.chip {{
  padding: 6px 12px;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 16px;
  font-size: 11.5px;
  cursor: pointer;
  transition: all 0.2s;
  color: var(--accent-d);
  font-weight: 500;
}}

.chip:hover {{
  background: var(--accent-l);
  border-color: var(--accent);
}}

.chat-input-area {{
  padding: 16px;
  border-top: 1px solid var(--border);
  display: flex;
  gap: 10px;
  align-items: center;
  background: var(--surface);
}}

.chat-input {{
  flex: 1;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 10px;
  font-size: 13px;
  outline: none;
  resize: none;
  background: var(--bg);
  transition: all 0.2s;
}}

.chat-input:focus {{
  border-color: var(--accent);
  background: #fff;
}}

.chat-send {{
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: var(--radius-sm);
  padding: 10px 16px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.2s;
}}

.chat-send:hover {{
  background: var(--accent-d);
}}

.typing-indicator {{
  display: flex;
  gap: 4px;
  padding: 4px 8px;
}}

.typing-dot {{
  width: 6px;
  height: 6px;
  background: var(--text3);
  border-radius: 50%;
  animation: typing 1.4s infinite ease-in-out both;
}}

.typing-dot:nth-child(1) {{ animation-delay: -0.32s; }}
.typing-dot:nth-child(2) {{ animation-delay: -0.16s; }}

@keyframes typing {{
  0%, 80%, 100% {{ transform: scale(0); }}
  40% {{ transform: scale(1); }}
}}

/* ===== Responsive ===== */
@media (max-width: 1024px) {{
  .paper-rail {{
    display: none;
  }}
  .app-container {{
    flex-direction: column;
  }}
  .sidebar {{
    width: 100%;
    height: auto;
    position: relative;
    border-right: none;
    border-bottom: 1px solid var(--border);
  }}
  .main-content {{
    height: auto;
  }}
  .sidebar-toggle {{
    display: none;
  }}
  .chat-drawer {{
    width: 100%;
    right: -100%;
  }}
}}

@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.01ms !important;
    scroll-behavior: auto !important;
  }}
}}
{copilot_css}
{paper_list_css}
{theme_css}
</style>
</head>
<body>

<div class="app-container">
  <aside class="sidebar">
    <div class="sidebar-header">
      <h1>🔬 Cell AI Console</h1>
      <p>自动追踪细胞生物学 × AI 前沿</p>
    </div>

    <div class="search-box">
      <label class="sr-only" for="searchInput">搜索论文</label>
      <input class="search-input" id="searchInput" type="text" placeholder="🔍 标题 / 应用 / 摘要 / 作者 / DOI" aria-label="搜索论文" oninput="doSearch(this.value)">
    </div>

    <button id="mobileFilterButton" type="button" onclick="openMobileFilters()" aria-haspopup="dialog">筛选论文</button>
    <div id="desktopFilterSlot"><div class="filter-group" id="paperFilters">
      <h3>筛选</h3>
      <div class="filter-buttons">
        <button class="fbtn active" onclick="doFilter('all', this)">全部 ({total})</button>
        <button class="fbtn" onclick="doFilter('code', this)">💻 有代码 ({has_code})</button>
        <button class="fbtn" onclick="doFilter('jev', this)">⚡ 综合分 ≥ 5.5 ({has_jev_high})</button>
        <button class="fbtn" onclick="doFilter('explainer', this)">📐 图解 ({has_explainer})</button>
        <a class="fbtn" href="explainers/index.html" style="text-decoration:none;display:inline-flex;align-items:center">📚 图解目录</a>
      </div>
      <div class="month-filter">
        <select class="month-select" id="monthSelect" aria-label="按公开月份筛选" onchange="doMonthFilter(this.value)">
          {month_options}
        </select>
      </div>
    </div>

    </div>
    <details class="stats-panel"><summary>数据概况 · {total} 篇</summary>
      <div class="stat-item">
        <div class="stat-label">发现论文 <span class="stat-val">{total}</span></div>
        <div class="progress-bar"><div class="progress-fill" style="width: 100%;"></div></div>
      </div>
      <div class="stat-item">
        <div class="stat-label">HTML 全文 <span class="stat-val">{has_html} / {total}</span></div>
        <div class="progress-bar"><div class="progress-fill" style="width: {has_html/total*100 if total else 0:.0f}%;"></div></div>
      </div>
      <div class="stat-item">
        <div class="stat-label">已核验代码链接 <span class="stat-val">{has_code} / {total}</span></div>
        <div class="progress-bar"><div class="progress-fill" style="width: {has_code/total*100 if total else 0:.0f}%;"></div></div>
      </div>
      <div class="stat-item">
        <div class="stat-label">图解 <span class="stat-val">{has_explainer} / {total}</span></div>
        <div class="progress-bar"><div class="progress-fill" style="width: {has_explainer/total*100 if total else 0:.0f}%;"></div></div>
      </div>
    </details>

    <div class="sidebar-footer">
      <div class="update-time">更新于: {generated_at}</div>
    </div>
  </aside>

  <button class="sidebar-toggle" id="sidebarToggle" onclick="toggleSidebar()" title="收起/展开侧边栏">◀</button>

  <main class="main-content">
    <div class="list-toolbar"><span id="resultCount" role="status" aria-live="polite"></span><div class="list-actions"><button id="expandBtn" type="button" onclick="toggleAll()">展开已显示论文</button><button type="button" onclick="resetPaperFilters()">重置筛选</button><button id="themeToggle" type="button" aria-label="切换到暗色模式">🌙 暗色</button></div></div>
    <p class="collection-info">{latest_note}按公开日期从新到旧排列 · arXiv 取首次提交日期（UTC），其他文献取发表或发布日期</p>
    <div id="emptyResults" hidden>没有找到匹配的论文。试试其他关键词，或重置筛选。</div>
    <div id="list" class="cards-flow">
      {cards_html}
    </div>
    <div class="list-more"><div id="loadMorePapers" role="status">继续向下滚动，自动载入更多论文</div></div>
  </main>
</div>

<dialog id="mobileFilters" aria-labelledby="filterDialogTitle"><div class="filter-dialog-header"><h2 id="filterDialogTitle">筛选论文</h2><button type="button" onclick="closeMobileFilters()" aria-label="关闭筛选">✕</button></div><div id="mobileFilterSlot"></div><button class="filter-apply" type="button" onclick="closeMobileFilters()">查看筛选结果</button></dialog>

{copilot_html}

<nav class="paper-rail" id="paperRail" aria-label="论文快速导航"></nav>

<div class="modal" id="modal">
  <button class="modal-btn modal-prev" id="modal-prev" type="button" aria-label="上一张">◀</button>
  <div class="modal-content" onclick="event.stopPropagation()">
    <img id="modal-img" alt="论文关键图示" />
    <div class="modal-caption" id="modal-caption"></div>
    <div class="modal-counter" id="modal-counter"></div>
  </div>
  <button class="modal-btn modal-next" id="modal-next" type="button" aria-label="下一张">▶</button>
  <button class="modal-close" id="modal-close" type="button" aria-label="关闭">✕</button>
</div>

<button class="btt" id="btt" onclick="window.scrollTo({{top:0,behavior:'smooth'}})" title="回到顶部">↑</button>

<script>
const PAPERS_DB = {js_papers_json};
const LLM_BASE = {json.dumps(BROWSER_LLM_BASE).replace(chr(60), chr(92) + "u003c")};
const LLM_MODEL = {json.dumps(BROWSER_LLM_MODEL).replace(chr(60), chr(92) + "u003c")};
let activeFilter = 'all';
let activeMonth = 'all';

{paper_list_js}

/* Image modal gallery */
const modalGallery = {{
  items: [],
  index: 0
}};

function renderModalImage(targetIndex) {{
  if (!modalGallery.items.length) return;
  if (targetIndex < 0) targetIndex = modalGallery.items.length - 1;
  if (targetIndex >= modalGallery.items.length) targetIndex = 0;
  modalGallery.index = targetIndex;

  const current = modalGallery.items[targetIndex];
  const modalImg = document.getElementById('modal-img');
  const modalCap = document.getElementById('modal-caption');
  const modalCounter = document.getElementById('modal-counter');
  const prevBtn = document.getElementById('modal-prev');
  const nextBtn = document.getElementById('modal-next');

  if (modalImg) modalImg.src = current.src;
  if (modalCap) modalCap.textContent = current.caption;
  if (modalCounter) {{
    modalCounter.textContent = `${{targetIndex + 1}} / ${{modalGallery.items.length}}`;
    modalCounter.style.display = modalGallery.items.length > 1 ? 'block' : 'none';
  }}

  const multi = modalGallery.items.length > 1;
  if (prevBtn) prevBtn.style.display = multi ? 'flex' : 'none';
  if (nextBtn) nextBtn.style.display = multi ? 'flex' : 'none';
}}

function openModal(target) {{
  let imgElem = null;
  let src = '';
  if (typeof target === 'string') {{
    src = target;
    const allImgs = Array.from(document.querySelectorAll('.fig-img'));
    imgElem = allImgs.find(i => i.src === src || i.getAttribute('src') === src);
  }} else if (target && target.tagName === 'IMG') {{
    imgElem = target;
    src = target.src || target.getAttribute('src');
  }}

  if (imgElem) {{
    const grid = imgElem.closest('.fig-grid');
    if (grid) {{
      const items = Array.from(grid.querySelectorAll('.fig-item'));
      modalGallery.items = items.map(item => {{
        const el = item.querySelector('.fig-img');
        return {{
          // 灯箱用原图；列表用预览图。
          src: el?.getAttribute('data-full') || el?.getAttribute('src') || '',
          caption: item.querySelector('.fig-cap')?.textContent.trim() || ''
        }};
      }});
      const foundIdx = items.findIndex(item => item.querySelector('.fig-img') === imgElem);
      modalGallery.index = foundIdx >= 0 ? foundIdx : 0;
    }} else {{
      modalGallery.items = [{{ src: src, caption: '' }}];
      modalGallery.index = 0;
    }}
  }} else {{
    modalGallery.items = [{{ src: src, caption: '' }}];
    modalGallery.index = 0;
  }}

  renderModalImage(modalGallery.index);
  document.getElementById('modal').classList.add('show');
}}

// 弹窗按键与遮罩关闭事件
document.getElementById('modal-prev')?.addEventListener('click', event => {{
  event.stopPropagation();
  renderModalImage(modalGallery.index - 1);
}});

document.getElementById('modal-next')?.addEventListener('click', event => {{
  event.stopPropagation();
  renderModalImage(modalGallery.index + 1);
}});

document.getElementById('modal-close')?.addEventListener('click', event => {{
  event.stopPropagation();
  document.getElementById('modal').classList.remove('show');
}});

document.getElementById('modal')?.addEventListener('click', event => {{
  if (event.target.id === 'modal') {{
    document.getElementById('modal').classList.remove('show');
  }}
}});

/* Back to top */
window.addEventListener('scroll', () => {{
  document.getElementById('btt').classList.toggle('show', window.scrollY > 400);
}});

/* Keyboard shortcuts: Escape closes modal, Arrow keys navigate */
document.addEventListener('keydown', event => {{
  const modal = document.getElementById('modal');
  if (!modal || !modal.classList.contains('show')) return;

  if (event.key === 'ArrowLeft') {{
    event.preventDefault();
    renderModalImage(modalGallery.index - 1);
  }} else if (event.key === 'ArrowRight') {{
    event.preventDefault();
    renderModalImage(modalGallery.index + 1);
  }} else if (event.key === 'Escape') {{
    modal.classList.remove('show');
  }}
}});

{copilot_js}

initPaperList();
</script>
</body>
</html>"""


# ============================================================
# Codebase Analysis (CodeGraph + RepoWiki)
# ============================================================
def cg_sync():
    """同步 CodeGraph 索引"""
    print("  [CodeGraph] Syncing index...")
    try:
        r = subprocess.run(
            ["codegraph", "sync", str(WORKSPACE)],
            capture_output=True, text=True, timeout=120
        )
        if r.returncode != 0:
            print(f"  [CodeGraph] Sync failed: {r.stderr[:200]}")
            return False
        return True
    except Exception as e:
        print(f"  [CodeGraph] Sync command error: {e}")
        return False


def cg_query(repo_name: str) -> dict:
    """用 CodeGraph 查询仓库的符号、结构"""
    repo_dir = WORKSPACE / "code" / repo_name
    if not repo_dir.exists():
        return {"error": f"repo dir not found: {repo_dir}"}

    result = {"files": [], "key_symbols": [], "top_files": []}

    # 1. 查询关键符号（类名、函数名）
    for query in ["class", "def ", "def train", "def predict", "def __init__"]:
        try:
            r = subprocess.run(
                ["codegraph", "query", query, "--limit", "5"],
                capture_output=True, text=True, timeout=30,
                cwd=str(repo_dir)
            )
            if r.returncode == 0 and r.stdout.strip():
                lines = [line for line in r.stdout.strip().split("\n") if line.strip()][:8]
                result["key_symbols"].extend(lines)
        except Exception:
            pass

    # 2. 获取文件结构
    try:
        r = subprocess.run(
            ["codegraph", "files", "--limit", "20"],
            capture_output=True, text=True, timeout=30,
            cwd=str(repo_dir)
        )
        if r.returncode == 0:
            result["files"] = [line.strip() for line in r.stdout.strip().split("\n") if line.strip()][:20]
    except Exception:
        pass

    # 3. 查看索引状态
    try:
        r = subprocess.run(
            ["codegraph", "status"],
            capture_output=True, text=True, timeout=15,
            cwd=str(repo_dir)
        )
        if r.returncode == 0:
            result["status"] = r.stdout.strip()[:500]
    except Exception:
        pass

    result["cg_available"] = bool(result["key_symbols"] or result["files"])
    return result


def rw_scan(repo_name: str, repo_path: Path) -> dict:
    """用 RepoWiki 扫描并生成 wiki 文档"""
    import requests
    result = {"scan_ok": False, "wiki_dir": "", "summary": ""}

    reports_dir = WORKSPACE / "reports"
    target_dir = reports_dir / f"{repo_name}_wiki"
    target_dir.mkdir(parents=True, exist_ok=True)

    try:
        # 生成 Markdown wiki
        r = subprocess.run(
            ["repowiki", "scan", str(repo_path), "-f", "markdown", "-o", str(target_dir), "-l", "zh"],
            capture_output=True, text=True, timeout=300
        )

        result["scan_ok"] = r.returncode == 0
        result["stdout"] = r.stdout.strip()[:1000]
        result["stderr"] = r.stderr.strip()[:500] if not result["scan_ok"] else ""

        # 检查生成了什么文件
        if target_dir.exists():
            files = list(target_dir.rglob("*.md"))
            result["generated_files"] = [str(f.relative_to(target_dir)) for f in files[:10]]
        else:
            result["generated_files"] = []

        result["wiki_dir"] = str(target_dir)

        # 后处理：用 Agents-A1 把 index.md 概览翻译成中文
        index_path = target_dir / "index.md"
        if index_path.exists():
            eng = index_path.read_text(encoding="utf-8")
            if len(eng) > 50 and not any('\u4e00' <= c <= '\u9fff' for c in eng[:200]):
                try:
                    resp = requests.post(
                        f"{LLM_BASE}/chat/completions",
                        json={"model": LLM_MODEL, "messages": [{"role": "user", "content": f"将以下项目概览翻译成中文，保持Markdown格式不变：\n\n{eng}"}], "temperature": 0.1, "max_tokens": 4096},
                        timeout=60
                    )
                    if resp.status_code == 200:
                        zh = resp.json()["choices"][0]["message"]["content"].strip()
                        if zh and len(zh) > len(eng) * 0.3:
                            index_path.write_text(zh, encoding="utf-8")
                            result["translated"] = True
                except Exception as e:
                    result["translation_error"] = str(e)
    except subprocess.TimeoutExpired:
        result["error"] = "timeout after 300s"
    except Exception as e:
        result["error"] = str(e)

    return result


def _process_inline_markdown(text):
    import re
    # Escape HTML
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    # Bold
    text = re.sub(r"\*\*(.*?)\*\*", r"<strong>\1</strong>", text)
    # Inline code
    text = re.sub(r"`(.*?)`", r'<code class="inline-code">\1</code>', text)
    # Links
    def repl_link(match):
        t = match.group(1)
        p = match.group(2)
        if p.endswith(".md"):
            p = p[:-3] + ".html"
        p_safe = html_mod.escape(p, quote=True)
        return f'<a href="{p_safe}">{t}</a>'
    text = re.sub(r"\[(.*?)\]\((.*?)\)", repl_link, text)
    return text


def render_markdown(md_content, is_sidebar=False):
    lines = md_content.split("\n")
    html_lines = []
    in_code_block = False
    in_list = False
    code_lang = ""
    code_content = []

    for line in lines:
        stripped = line.strip()

        # Code blocks
        if stripped.startswith("```"):
            if in_code_block:
                code_text = "\n".join(code_content)
                code_text = code_text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                safe_lang = html_mod.escape(re.sub(r'[^a-zA-Z0-9_+-]', '', code_lang), quote=True)
                html_lines.append(f'<pre class="code-block"><code class="language-{safe_lang}">{code_text}</code></pre>')
                in_code_block = False
                code_content = []
            else:
                in_code_block = True
                code_lang = stripped[3:].strip()
            continue

        if in_code_block:
            code_content.append(line)
            continue

        # Lists
        is_list_item = stripped.startswith("- ") or stripped.startswith("* ") or (len(stripped) > 2 and stripped[0].isdigit() and stripped[1] == "." and stripped[2] == " ")
        if is_list_item:
            if not in_list:
                html_lines.append("<ul>")
                in_list = True
            item_text = stripped[2:].strip()
            item_text = _process_inline_markdown(item_text)
            html_lines.append(f"<li>{item_text}</li>")
            continue
        else:
            if in_list:
                html_lines.append("</ul>")
                in_list = False

        # Empty lines
        if not stripped:
            html_lines.append("<br>")
            continue

        # Headings
        if stripped.startswith("#"):
            level = 0
            while level < len(stripped) and stripped[level] == "#":
                level += 1
            if level <= 6 and level < len(stripped) and stripped[level] == " ":
                heading_text = stripped[level:].strip()
                heading_text = _process_inline_markdown(heading_text)
                html_lines.append(f"<h{level}>{heading_text}</h{level}>")
                continue

        # Paragraph
        line_text = _process_inline_markdown(stripped)
        html_lines.append(f"<p>{line_text}</p>")

    if in_list:
        html_lines.append("</ul>")

    return "\n".join(html_lines)


def wrap_wiki_page(title, repo_name, body_html, sidebar_html, back_link):
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Outfit:wght@500;600;700&display=swap');

:root {{
  --bg: #f8fafc;
  --surface: #ffffff;
  --surface-alt: #f1f5f9;
  --border: #e2e8f0;
  --border-h: #cbd5e1;
  --text: #0f172a;
  --text2: #475569;
  --text3: #64748b;
  --accent: #4f46e5;
  --accent-l: #e0e7ff;
  --accent-d: #3730a3;

  --radius: 12px;
  --radius-sm: 8px;
  --font: 'Inter', system-ui, -apple-system, sans-serif;
  --font-title: 'Outfit', 'Georgia', serif;
  --font-mono: 'JetBrains Mono', 'Fira Code', monospace;
}}

* {{
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}}

body {{
  font-family: var(--font);
  background: var(--bg);
  color: var(--text);
  line-height: 1.6;
  display: flex;
  flex-direction: column;
  height: 100vh;
  height: 100dvh;
  overflow: hidden;
}}

.navbar {{
  height: 56px;
  background: linear-gradient(135deg, var(--accent-d) 0%, var(--accent) 100%);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  box-shadow: 0 2px 8px rgba(0,0,0,0.1);
  z-index: 100;
  flex-shrink: 0;
}}

.navbar-brand {{
  font-family: var(--font-title);
  font-weight: 700;
  font-size: 16px;
}}

.back-btn {{
  background: rgba(255,255,255,0.15);
  color: #fff;
  border: 1px solid rgba(255,255,255,0.2);
  padding: 6px 12px;
  border-radius: var(--radius-sm);
  font-size: 12px;
  text-decoration: none;
  font-weight: 600;
  transition: background 0.2s;
}}

.back-btn:hover {{
  background: rgba(255,255,255,0.25);
}}

.container {{
  display: flex;
  flex: 1;
  overflow: hidden;
}}

.sidebar {{
  width: 260px;
  background: var(--surface);
  border-right: 1px solid var(--border);
  padding: 24px;
  overflow-y: auto;
  flex-shrink: 0;
}}

.sidebar ul {{
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 12px;
}}

.sidebar li {{
  font-size: 14px;
}}

.sidebar a {{
  color: var(--text2);
  text-decoration: none;
  font-weight: 500;
  transition: color 0.15s;
  display: block;
}}

.sidebar a:hover {{
  color: var(--accent);
}}

.sidebar h1, .sidebar h2, .sidebar h3, .sidebar h4 {{
  font-size: 11px;
  text-transform: uppercase;
  color: var(--text3);
  font-weight: 700;
  margin-top: 16px;
  margin-bottom: 8px;
  letter-spacing: 0.5px;
}}

.sidebar h1:first-child, .sidebar h2:first-child, .sidebar h3:first-child {{
  margin-top: 0;
}}

.content-area {{
  flex: 1;
  padding: 40px;
  overflow-y: auto;
  background: #fff;
}}

.markdown-body {{
  max-width: 800px;
  margin: 0 auto;
}}

.markdown-body h1 {{
  font-family: var(--font-title);
  font-size: 28px;
  font-weight: 700;
  margin-bottom: 20px;
  border-bottom: 1px solid var(--border);
  padding-bottom: 8px;
}}

.markdown-body h2 {{
  font-size: 20px;
  margin-top: 24px;
  margin-bottom: 16px;
  border-bottom: 1px solid var(--border);
  padding-bottom: 6px;
}}

.markdown-body h3 {{
  font-size: 16px;
  margin-top: 20px;
  margin-bottom: 12px;
}}

.markdown-body p {{
  margin-bottom: 16px;
}}

.markdown-body ul, .markdown-body ol {{
  margin-bottom: 16px;
  padding-left: 20px;
}}

.markdown-body li {{
  margin-bottom: 6px;
}}

.markdown-body a {{
  color: var(--accent);
  text-decoration: none;
}}

.markdown-body a:hover {{
  text-decoration: underline;
}}

.code-block {{
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 16px;
  overflow-x: auto;
  margin-bottom: 16px;
}}

.code-block code {{
  font-family: var(--font-mono);
  font-size: 13px;
  color: #0f172a;
}}

.inline-code {{
  font-family: var(--font-mono);
  background: var(--surface-alt);
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 12px;
  color: var(--accent-d);
}}

@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.01ms !important;
    scroll-behavior: auto !important;
  }}
}}
</style>
</head>
<body>

<header class="navbar">
  <div class="navbar-brand">🔬 Cell AI Console / {repo_name} Wiki</div>
  <a href="{back_link}" class="back-btn">返回主控制台</a>
</header>

<div class="container">
  <aside class="sidebar">
    {sidebar_html}
  </aside>

  <main class="content-area">
    <article class="markdown-body">
      {body_html}
    </article>
  </main>
</div>

</body>
</html>
"""


def prune_sidebar(sidebar_md: str) -> str:
    """过滤掉 _sidebar.md 中无关的本地工具链节点，如 .codegraph, .github 等"""
    lines = sidebar_md.split("\n")
    cleaned = []
    for line in lines:
        if any(x in line.lower() for x in [".codegraph", ".github", "rw_test"]):
            continue
        cleaned.append(line)
    return "\n".join(cleaned)


def compile_wiki_to_html(wiki_dir: Path, repo_name: str):
    """将 wiki 目录下的所有 markdown 文件转化为本地静态 HTML，实现完全的无CORS离线导航"""
    import re
    import requests

    # 1. 查找并生成 Sidebar
    sidebar_file = wiki_dir / "_sidebar.md"
    sidebar_html = ""
    if sidebar_file.exists():
        try:
            sidebar_md = sidebar_file.read_text(encoding="utf-8")
            sidebar_md = prune_sidebar(sidebar_md)
            sidebar_html = render_markdown(sidebar_md, is_sidebar=True)
        except Exception as e:
            print(f"   [WARN] Failed to parse _sidebar.md: {e}")

    # 2. 递归遍历编译所有的 md 文件
    for f in list(wiki_dir.rglob("*.md")):
        # 排除 _sidebar.md 和系统冗余模块
        if f.name == "_sidebar.md" or any(x in f.name.lower() for x in [".codegraph", ".github"]):
            try:
                # 删除冗余文件以保持目录整洁
                f.with_suffix(".html").unlink(missing_ok=True)
                f.unlink(missing_ok=True)
            except Exception:
                pass
            continue

        try:
            md_content = f.read_text(encoding="utf-8")

            # 检测是否为纯英文，如果是则调用本地 LLM 自动翻译成中文
            has_chinese = any('\u4e00' <= c <= '\u9fff' for c in md_content[:600])
            if len(md_content.strip()) > 30 and not has_chinese:
                print(f"   [AI Translate] Translating {f.name} into Chinese...")
                try:
                    resp = requests.post(
                        f"{LLM_BASE}/chat/completions",
                        json={
                            "model": LLM_MODEL,
                            "messages": [
                                {
                                    "role": "user",
                                    "content": f"将以下代码库文档翻译成中文，保持Markdown格式与文件/图片链接（例如 [Link](path.md)）的路径完全不变，仅翻译链接文本与正文：\n\n{md_content}"
                                }
                            ],
                            "temperature": 0.1,
                            "max_tokens": 4096
                        },
                        timeout=120
                    )
                    if resp.status_code == 200:
                        translated_text = resp.json()["choices"][0]["message"]["content"].strip()
                        if translated_text and len(translated_text) > 10:
                            md_content = translated_text
                            f.write_text(md_content, encoding="utf-8")
                            print("     ✓ Translated and cached.")
                except Exception as e:
                    print(f"     [WARN] Translation failed for {f.name}: {e}")

            body_html = render_markdown(md_content, is_sidebar=False)

            # 计算返回主页的相对路径
            rel_path = f.relative_to(wiki_dir)
            depth = len(rel_path.parts) - 1
            back_link = "../" * depth + "../../index.html"

            # 对 sidebar 中的超链接做路径修正
            adjusted_sidebar_html = sidebar_html
            if depth > 0:
                prefix = "../" * depth
                def fix_side_links(match):
                    link = match.group(1)
                    if not link.startswith("http") and not link.startswith("/"):
                        return f'href="{prefix}{link}"'
                    return match.group(0)
                adjusted_sidebar_html = re.sub(r'href="([^"]+)"', fix_side_links, sidebar_html)

            # 包装成 HTML
            page_title = f"{repo_name} Wiki — {f.stem}"
            html_content = wrap_wiki_page(page_title, repo_name, body_html, adjusted_sidebar_html, back_link)

            # 输出到同名 .html 文件
            out_file = f.with_suffix(".html")
            out_file.write_text(html_content, encoding="utf-8")
        except Exception as e:
            print(f"   [WARN] Failed to compile {f.name} to html: {e}")


def generate_combined_report(repo_name: str, gh_repo: str, cg_data: dict,
                            rw_data: dict, old_report: str) -> str:
    """合并 CodeGraph + RepoWiki + 原有分析报告"""
    lines = []
    lines.append(f"# {repo_name} — 综合分析报告")
    lines.append("")
    lines.append(f"- **GitHub**: {gh_repo}")
    lines.append(f"- **分析时间**: {datetime.now().isoformat()}")
    lines.append("")
    lines.append("---")
    lines.append("")

    # CodeGraph 部分
    lines.append("## CodeGraph 知识图谱分析")
    lines.append("")
    if cg_data.get("error"):
        lines.append(f"> CodeGraph: {cg_data['error']}")
    else:
        if cg_data.get("key_symbols"):
            lines.append("### 关键符号")
            for s in cg_data["key_symbols"][:10]:
                lines.append(f"- `{s}`")
        if cg_data.get("files"):
            lines.append("### 文件结构")
            for f in cg_data["files"][:15]:
                lines.append(f"- {f}")
        if cg_data.get("status"):
            lines.append("### 索引状态")
            lines.append("```")
            lines.append(cg_data["status"])
            lines.append("```")
    lines.append("")

    # RepoWiki 部分
    lines.append("## RepoWiki 文档生成")
    lines.append("")
    if rw_data.get("error"):
        lines.append(f"> RepoWiki: {rw_data['error']}")
    elif rw_data.get("scan_ok"):
        lines.append("- ✅ 扫描成功")
        lines.append(f"- 📁 Wiki 目录: `{rw_data.get('wiki_dir', '')}`")
        if rw_data.get("generated_files"):
            lines.append("- 📄 生成文件:")
            for f in rw_data["generated_files"]:
                lines.append(f"  - {f}")
        if rw_data.get("stdout"):
            lines.append(f"- 输出: {rw_data['stdout']}")
    else:
        lines.append(f"- ❌ 扫描失败: {rw_data.get('stderr', 'unknown')}")
    lines.append("")

    lines.append("## 原有子代理分析报告")
    lines.append("")
    if old_report:
        lines.append("```")
        lines.append(old_report[:3000])
        lines.append("```")
        lines.append("")
        lines.append("> 完整报告: [subagent_report.md](subagent_report.md)")
    else:
        lines.append("暂无原有分析报告")

    return "\n".join(lines)


def analyze_cloned_repos(papers, force=False):
    """Deprecated: local repository analysis is permanently disabled."""
    print("⏭  Local repository analysis is disabled; use gread_remote.py instead.")
    return
    # 本地克隆分析已永久停用；远程静态分析走 gread_remote.py。


# ============================================================
# Main
# ============================================================
def main():
    parser = argparse.ArgumentParser(description="Cell AI Research 论文索引生成器 v2")
    parser.add_argument("--offline", action="store_true", help="仅用已有缓存生成页面，不调用模型、下载图片或检查链接")
    parser.add_argument("--no-translate", action="store_true", help="跳过 LLM 翻译+摘要")
    parser.add_argument("--no-images", action="store_true", help="跳过 HTML 图片提取")
    parser.add_argument("--refresh-images", action="store_true", help="重新下载 arXiv 原图并刷新图片缓存")
    parser.add_argument("--force-translate", action="store_true", help="强制重新翻译全部")
    parser.add_argument("--no-ollama-translate", action="store_true", help="禁用 Ollama 翻译，改用 Agents-A1 翻译")
    parser.add_argument("--no-code-analysis", action="store_true", help="跳过 gread 代码报告的 LLM 提炼（保留现有缓存）")
    parser.add_argument("--force-code-analysis", action="store_true", help="兼容参数；不会启用本地代码分析")
    args = parser.parse_args()

    if args.offline:
        args.no_translate = True
        args.no_images = True
        args.no_code_analysis = True

    # 全局切换翻译后端
    global USE_OLLAMA_TRANSLATE
    if args.no_ollama_translate:
        USE_OLLAMA_TRANSLATE = False

    _record_pipeline_stage("pipeline", "started")
    pipeline_failures = []

    # Load
    if not PAPERS_FILE.is_file():
        raise SystemExit("缺少 papers.json。首次在 Git 检出目录构建时，请运行 python tools/init_papers.py")
    print("📚 Loading papers.json...")
    with open(PAPERS_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    papers = build_explainer_index.public_papers(data["database"])
    print(f"   Found {len(papers)} papers")

    print("🌐 Code repositories are analyzed remotely through gread; local cloning is disabled.")

    # Translate + Summarize (parallel)
    translations = _load_translations()
    if not args.no_translate:
        print("🌐 Translating + summarizing (parallel)...")
        translations = _run_recorded_stage(
            "translations",
            lambda: translate_and_summarize(papers, translations, force=args.force_translate),
        )
    else:
        print("⏭  Skipping translation (--no-translate)")

    # Extract figures
    if not args.no_images:
        print("🖼  Extracting figures from arXiv HTML...")
        figure_failures = _run_recorded_stage(
            "figures",
            lambda: extract_all_figures(papers, force=args.refresh_images),
        )
        pipeline_failures.extend(figure_failures)
        if figure_failures:
            _record_pipeline_stage(
                "figures",
                "incomplete",
                failure_count=len(figure_failures),
                failures=figure_failures[:50],
            )
    else:
        print("⏭  Skipping image extraction (--no-images)")

    # Generate HTML
    print("🏗  Generating HTML...")
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M")

    # LLM 把 gread 代码分析 dump 提炼成中文总结（增量，缓存于 data/code_summaries.json）
    code_summaries = _load_code_summaries()
    if not args.no_translate and not args.no_code_analysis:
        print("🔎 Summarizing code repositories...")
        code_summaries = _run_recorded_stage(
            "code_summaries",
            lambda: summarize_code_repositories(
                papers,
                code_summaries,
                force=args.force_code_analysis,
                pipeline_failures=pipeline_failures,
            ),
        )
    else:
        print("⏭  Skipping code summary (--no-translate/--no-code-analysis)")

    arxiv_html_status = _run_recorded_stage(
        "arxiv_links",
        lambda: refresh_arxiv_link_status(papers, offline=args.offline),
    )
    homepage, _ = homepage_catalog(
        papers, WORKSPACE / 'explainers' / 'applications', PAPER_CONTEXT_DIR / 'application-abstracts.json',
    )
    html_content = _run_recorded_stage(
        "html_render",
        lambda: generate_html(
            homepage,
            translations,
            generated_at,
            arxiv_html_status=arxiv_html_status,
            code_summaries=code_summaries,
            evidence_manifest=export_evidence(
                papers,
                PAPER_CONTEXT_DIR,
                WORKSPACE / "data" / "evidence",
            ),
        ),
    )

    # 原子写入：先写临时文件再替换，写一半被终止不会破坏现有页面。
    temp_output = OUTPUT_FILE.with_suffix(".html.tmp")
    temp_output.write_text(html_content, encoding="utf-8")
    temp_output.replace(OUTPUT_FILE)
    size_kb = len(html_content) / 1024
    print(f"✅ Output: {OUTPUT_FILE} ({size_kb:.0f} KB)")

    # 图解目录与页面同源，放在同一构建步骤里，避免新增论文有页无目录。
    build_explainer_index.build(homepage, arxiv_html_status, translations)

    if pipeline_failures:
        _record_pipeline_stage(
            "pipeline",
            "incomplete",
            failure_count=len(pipeline_failures),
            failures=pipeline_failures[:50],
        )
        sample = "; ".join(
            f"{item['stage']}:{item['paper_id']}:{item['error']}"
            for item in pipeline_failures[:5]
        )
        raise RuntimeError(
            f"pipeline completed with {len(pipeline_failures)} reported failures: {sample}"
        )

    _record_pipeline_stage("pipeline", "completed", failure_count=0)
    print("Done!")


if __name__ == "__main__":
    main()
