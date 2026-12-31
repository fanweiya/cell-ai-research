"""供应商错误文本判定与翻译缓存清洗（单一实现，零第三方依赖）。

判定逻辑只此一份：generate_index（翻译流水线）与 tools/validate_translations
（入库前校验）都从这里 import，不再各存一份手工同步的副本——副本会漂移，
且兜底副本曾缺 isinstance 守卫、非字符串字段直接 TypeError 崩溃（#631 N3）。
本模块只用标准库，任何环境下都可导入；导入失败即环境损坏，应响亮报错，
而不是退回一份可能过时的复制品继续跑。

判定口径（见 #399/#403/#631）：
- 强标记是供应商话术的特异短语，正常译文不会出现，单个命中即判定；
- 弱标记（产品名/通用词）可能出现在合法译文里——如标题提到豆包模型、
  会员制平台、计费 quota——按概念组计数，至少两个不同概念组同时命中
  才判定；同组中英并记（如豆包与 doubao）只算一组，不重复计数；
- URL 弱标记同理按概念组计数、跨 URL 只计组不计出现次数（#631 N1）：
  同一合法项目链接在多少个 URL 里出现同一弱标记都只算一组。
- 正文池与 URL 池隔离：正文强/弱标记只对剥掉 URL 后的正文计数，URL
  只走 URL 自己的强/弱计数，URL 里的子串不回流正文池。否则正文一个
  弱词（如 quota）加上项目链接里的产品名子串（如 github.com/doubao-lab）
  就凑满两个弱组误判（DSH 二轮复核新发现）。
"""
from __future__ import annotations

import re
from collections import Counter

# 供应商错误提示特征：额度耗尽/订阅推销/服务不可用等非翻译文本。
# 命中即视为翻译失败，绝不能写入缓存或展示（见 #399/#403）。
PROVIDER_ERROR_STRONG_MARKERS = [
    "额度已用完", "额度耗尽", "免费额度", "开通订阅", "订阅畅享",
    "开通豆包", "豆包订阅", "余额不足", "请充值",
    "rate limit", "too many requests", "service unavailable",
    "upgrade your plan",
]
# 弱标记按概念分组计数：豆包与 doubao 是同一产品的中英写法，合法标题
# 常中英并记，只能算一组，不能重复计数凑满阈值。
PROVIDER_ERROR_WEAK_MARKER_GROUPS = [
    ("豆包", "doubao"),
    ("会员",),
    ("quota",),
    ("subscription",),
    ("insufficient",),
]
# 译文里允许出现项目链接（GitHub、HuggingFace、项目主页等），只有订阅/付费/
# 额度类链接才是供应商错误文本的特征（如 #399 的豆包订阅链接，含追踪参数）。
# 强标记是付费漏斗/追踪参数，特异性高，单个命中即判定；弱标记（产品域名、
# /pay、/pricing 路径段）可能出现在合法项目链接里，须至少两个不同概念组
# 同时命中才判定。
SUSPICIOUS_URL_STRONG_MARKERS = [
    "member/subscription", "/subscribe",
    "com_quota_cost", "custom_tracing", "subs_purchase", "trigger_scene",
    "quota_limit", "quota_cost",
]
# URL 弱标记概念组：产品域名一组、付费路径段一组。计数时对全部 URL
# 取并集——同一组在多个 URL 里反复出现只算一组（#631 N1 的误杀来源
# 正是旧实现按「每 URL × 每标记」累加出现次数）。
SUSPICIOUS_URL_WEAK_MARKER_GROUPS = [
    ("doubao",),
    ("/pricing", "/pay"),
]
# URL 字符集只取 ASCII 合法字符（RFC 3986 的 unreserved/reserved 与 % 编码）：
# 不能用 \S+——它会把 URL 后无空白紧跟的中文正文与中文标点一并吞进匹配，
# 正文池剥离时连带删掉这段正文，「URL 后紧随报错话术」即被漏判（DSH r3）。
_URL_RE = re.compile(r"https?://[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+")

# 缓存中会被清洗检查的译文字段。
TRANSLATION_FIELDS = ("title_zh", "abstract_zh", "key_points_zh")

# 核心要点的四个固定标签（与 generate_index 的生成提示词一致）。结构校验
# 只此一份：生成端质量门与入库前校验共用，避免两处口径漂移。
KEY_POINT_LABELS = ("问题与价值", "方法创新", "实验结论", "局限与应用")
_KEY_POINT_MARKER_RE = re.compile(
    r"([1-4])[.、]\s*(问题与价值|方法创新|实验结论|局限与应用)\s*[：:]")


def key_points_structure_issue(text):
    """核心要点结构校验：四个标签须在全文（含句中）恰好各出现一次、
    编号与顺序与规定一致。合格返回 ""，不合格返回问题描述。

    只数行首编号会漏掉句中重复标签：2611.35983v1 的 key_points_zh 曾被
    拼进一段残缺的重复开头（「…本文以1. 问题与价值：…」），行首计数仍是
    4 条、校验放行，公开页要点首条断成残句（#676）。空值/非字符串不在
    此处判，由调用方按各自语义处理（生成端判不合格、校验端跳过空字段）。
    """
    if not isinstance(text, str) or not text.strip():
        return ""
    markers = _KEY_POINT_MARKER_RE.findall(text)
    if len(markers) != len(KEY_POINT_LABELS):
        return f"要点标签应恰好 {len(KEY_POINT_LABELS)} 个，实测 {len(markers)} 个"
    for index, (number, label) in enumerate(markers):
        if int(number) != index + 1 or label != KEY_POINT_LABELS[index]:
            return "要点标签编号或顺序与规定不一致"
    return ""


def looks_like_provider_error(text):
    """识别供应商额度/订阅/服务异常提示文本，而非正常翻译。"""
    if not isinstance(text, str) or not text:
        return False
    urls = _URL_RE.findall(text)
    # 池隔离：正文计数前先剥掉 URL，链接里的子串（如 doubao-lab 仓库名）
    # 不许回流正文池凑弱组；URL 只在下面走自己的强/弱计数。
    body = _URL_RE.sub(" ", text).lower()
    if any(marker.lower() in body for marker in PROVIDER_ERROR_STRONG_MARKERS):
        return True
    weak_hits = sum(
        1
        for group in PROVIDER_ERROR_WEAK_MARKER_GROUPS
        if any(marker.lower() in body for marker in group)
    )
    for url in urls:
        if any(marker in url.lower() for marker in SUSPICIOUS_URL_STRONG_MARKERS):
            return True
    url_weak_hits = sum(
        1
        for group in SUSPICIOUS_URL_WEAK_MARKER_GROUPS
        if any(marker in url.lower() for url in urls for marker in group)
    )
    return weak_hits >= 2 or url_weak_hits >= 2


def is_usable_translation(text, min_chinese=10):
    """缓存复用/入库前的可用性判定：有足量中文且不是供应商错误文本。"""
    if not isinstance(text, str):
        return False
    return (
        len(re.findall(r"[\u4e00-\u9fff]", text or "")) >= min_chinese
        and not looks_like_provider_error(text)
    )


def clean_translation_cache(data):
    """原地清空缓存中命中供应商错误文本的字段，返回被清空的
    「pid:field」列表（供调用方做审计留痕，见 #631 N2）。"""
    cleared = []
    for pid, entry in data.items():
        if not isinstance(entry, dict):
            continue
        for field in TRANSLATION_FIELDS:
            if looks_like_provider_error(entry.get(field, "")):
                entry[field] = ""
                cleared.append(f"{pid}:{field}")
    return cleared


# 数值 token 归一与译文质量判定（2026-12-31 自 generate_index.py 拆入，
# 逻辑未改；generate_index 以原名 re-export，调用方与测试无需改）。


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
    if looks_like_provider_error(translated):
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
