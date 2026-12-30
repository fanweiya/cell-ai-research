#!/usr/bin/env python3
"""入库前校验 data/translations.json（见 #402/#403）。

用法：
  python3 tools/validate_translations.py                 # 全量校验当前文件
  python3 tools/validate_translations.py --since HEAD    # 另列出相对某基线新增/改动的条目，
                                                         # 供提交信息如实写范围（提交信息须列出全部新增编号）

校验项：每条 title_zh/abstract_zh/key_points_zh 不得是供应商错误文本
（额度耗尽/订阅推销/服务异常等），title_zh/abstract_zh 须含足量中文，
key_points_zh 须通过要点结构校验（四标签恰好各一次、编号顺序正确）。
任一不合格即退出码 1，并列出全部不合格编号；提交 data/translations.json 前必须跑过本脚本。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRANSLATIONS = ROOT / "data" / "translations.json"

sys.path.insert(0, str(ROOT))
# 判定逻辑只有 translation_quality 一份（零第三方依赖，任何环境可导入）；
# 此处不再自带兜底副本——副本与主实现会漂移，且旧兜底缺 isinstance
# 守卫、非字符串字段会 TypeError 崩溃（#631 N3/N5）。导入失败即仓库
# 不完整，让它响亮报错退出，不要带一份可能过时的复制品继续校验。
from translation_quality import (  # noqa: E402
    is_usable_translation as _is_usable_translation,
    key_points_structure_issue as _key_points_structure_issue,
    looks_like_provider_error as _looks_like_provider_error,
)


def _load_at_ref(ref: str) -> dict:
    # 基线读失败必须报错退出：静默当空基线会把全部条目报成「新增」，
    # 提交信息范围随之写错（快速失败，不吞错）。
    out = subprocess.run(
        ["git", "show", f"{ref}:data/translations.json"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    if out.returncode != 0:
        detail = out.stderr.strip() or f"git show 退出码 {out.returncode}"
        raise ValueError(f"读基线 {ref} 的 data/translations.json 失败：{detail}")
    try:
        data = json.loads(out.stdout)
    except json.JSONDecodeError as error:
        raise ValueError(f"基线 {ref} 的 data/translations.json 不是合法 JSON：{error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"基线 {ref} 的 data/translations.json 顶层不是对象")
    return data


def validate(data: dict) -> list[str]:
    """返回不合格条目描述列表（空表示全部通过）。"""
    problems = []
    for pid in sorted(data):
        entry = data.get(pid)
        if not isinstance(entry, dict):
            problems.append(f"{pid}：条目不是对象")
            continue
        title = entry.get("title_zh", "")
        abstract = entry.get("abstract_zh", "")
        key_points = entry.get("key_points_zh", "")
        if title and not _is_usable_translation(title, min_chinese=2):
            problems.append(f"{pid}：title_zh 不可用（无有效中文或疑似供应商错误文本）")
        if abstract and not _is_usable_translation(abstract):
            problems.append(f"{pid}：abstract_zh 不可用（无有效中文或疑似供应商错误文本）")
        if key_points and _looks_like_provider_error(key_points):
            problems.append(f"{pid}：key_points_zh 疑似供应商错误文本")
        elif key_points:
            # 要点结构校验与生成端质量门共用 translation_quality 单一实现：
            # 标签重复/缺失/乱序（如句中拼入残缺的重复标签，#676）同样判不合格。
            issue = _key_points_structure_issue(key_points)
            if issue:
                problems.append(f"{pid}：key_points_zh 结构不合格（{issue}）")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="校验 data/translations.json 入库数据")
    parser.add_argument("--since", default=None,
                        help="git 基线（如 HEAD）：另列出相对基线新增/改动的条目编号")
    args = parser.parse_args()

    try:
        data = json.loads(TRANSLATIONS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        print(f"读缓存失败 {TRANSLATIONS}：{error}", file=sys.stderr)
        return 1
    if not isinstance(data, dict):
        print("缓存顶层不是对象", file=sys.stderr)
        return 1

    baseline = None
    if args.since:
        try:
            baseline = _load_at_ref(args.since)
        except ValueError as error:
            print(str(error), file=sys.stderr)
            return 1

    problems = validate(data)
    if problems:
        print(f"校验不通过：{len(problems)} 项")
        for problem in problems:
            print(f"  ✗ {problem}")
        print("请先清空/重译上述条目再提交（不要把供应商错误文本入库）。")
        return 1
    print(f"校验通过：{len(data)} 条全部可用")

    if baseline is not None:
        changed = sorted(
            pid for pid, entry in data.items()
            if baseline.get(pid) != entry
        )
        added = [pid for pid in changed if pid not in baseline]
        print(f"相对 {args.since} 改动 {len(changed)} 条，其中新增 {len(added)} 条：")
        for pid in changed:
            print(f"  {'+ ' if pid in added else '~ '}{pid}")
        if added:
            print("建议提交信息：data: 补 " + "、".join(added) + " 中译"
                  + (f"（另改动 {len(changed) - len(added)} 条）" if len(changed) > len(added) else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
