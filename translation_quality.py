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
