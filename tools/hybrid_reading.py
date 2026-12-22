from __future__ import annotations

import base64
import mimetypes
import re
import sys
from decimal import Decimal
from pathlib import Path

from bs4 import BeautifulSoup

from tools import paper_evidence as evidence
from tools.add_paper_figures import minimum_originals

NUMBER = re.compile(r'[-+−]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)\s*%?')
METRIC = re.compile(
    r'(?<![A-Za-z0-9])(?:AJI|F[_\s{]*1}?|PQ|DQ|SQ|m?IoU|Dice|AUC|AUROC|AP|mAP|precision|recall|accuracy|MAE|RMSE|PSNR|SSIM)(?![A-Za-z0-9])'
    r'|准确率|召回率|精确率|准确度|查准率|查全率', re.I,
)


def display_heading(text):
    return text.replace(r'\uparrow', '↑').replace(r'\downarrow', '↓')


def manual_score(text):
    for sentence in re.split(r'[。！？；\n]', text):
        sentence = re.sub(r'(?:阈值|门槛|阈值为|门槛为|IoU\s*[≥>])\s*0?\.\d+|0?\.\d+\s*(?:的|为)?(?:阈值|门槛)', '', sentence)
        if not METRIC.search(sentence):
            continue
        if re.search(r'(?<![A-Za-z0-9])(?:0?\.\d+|\d+(?:\.\d+)?\s*[%％])(?!\d|\s*(?:[μµnu]?m\b|毫米|微米|像素))', sentence):
            return True
    return False


def require(condition, message):
    if not condition:
        raise ValueError(message)


def column_data(rows, column, selected, metric, dataset):
    require(rows and 1 < column <= len(rows[0]), '请核对原表列号，首列为方法')
    require(len(selected) >= 2 and len(set(selected)) == len(selected), '至少比较两个不同数据行')
    require(min(selected) > 1 and max(selected) <= len(rows), '数据行超出表格范围')
    col = column - 1
    headers = []
    for row in rows[:min(selected) - 1]:
        require(col < len(row), '原表列数不一致，请引用原文片段')
        cell = row[col]
        if NUMBER.fullmatch(cell) or cell in {'–', '—', '-', 'N/A'}:
            break
        if cell and cell not in headers:
            headers.append(cell)
    require(headers, '当前列缺少可核对的表头')
    labels = [label for label in (metric, dataset) if label]
    require(len(set(labels)) == len(labels) == min(2, len(headers)) and set(labels) <= set(headers),
            f'第 {column} 列表头为 {headers}，请逐项填写指标和数据集')
    known = [h for h in headers if METRIC.search(h)]
    if len(known) == 1:
        require(metric == known[0], f'第 {column} 列对应的指标为 {known[0]}')
    values = []
    for i in selected:
        row = rows[i - 1]
        require(len(row) == len(rows[0]) and row[0], f'第 {i} 行缺少方法或列数不一致')
        value = row[col]
        require(NUMBER.fullmatch(value), f'第 {i} 行第 {column} 列缺少独立数值，请核对原表或使用原文片段')
        unit = '%' if value.endswith('%') else ''
        require(not values or values[0][2] == unit, '比较行的单位不一致')
        values.append((row[0], Decimal(value.removesuffix('%').replace('−', '-').strip()), unit))
    return headers, values


def element(doc, name, text=None, **attrs):
    el = doc.new_tag(name, attrs=attrs)
    if text is not None:
        el.string = text
    return el


TEX_SYNTAX = re.compile(r'\\[a-zA-Z]{2,}|[_^]\{')
TEX_DELIMITERS = re.compile(r'\\[()\[\]]|\$\$|(?<!\\)\$[^$\n]+(?<!\\)\$')
SUBSCRIPT = re.compile(
    r'(?<![A-Za-z0-9_`.])([A-Za-zα-ωΑ-ΩỹÊ][\u0300-\u036f]*)_'
    r'([A-Za-z0-9α-ωΑ-Ω]{1,2}|min|max|out|pred|exec|naive|near|inst|seg)(?![A-Za-z0-9_`])'
)


def format_subscripts(doc):
    # 仅排印解说文字中的数学下标；代码、原文和公式内部按各自的规则处理。
    for raw in doc.main.find_all(string=SUBSCRIPT):
        if raw.parent.name not in ('p', 'strong', 'h3', 'figcaption') or raw.find_parent(['pre', 'code', 'a', 'svg', 'details']):
            continue
        if raw.find_parent(attrs={'data-tex': True}) or '://' in raw:
            continue
        parts = []
        start = 0
        for match in SUBSCRIPT.finditer(raw):
            parts.extend([raw[start:match.end(1)], element(doc, 'sub', match[2])])
            start = match.end()
        if start < len(raw):
            parts.append(raw[start:])
        raw.replace_with(*parts)


def result_text(doc, tag, text, **attrs):
    # 只处理原表和引文的展示副本，保留核对用的原始文本。
    el = element(doc, tag, **attrs)
    for part in re.split(r'(\s+)', text):
        if TEX_SYNTAX.search(part):
            el.append(element(doc, 'span', part, **{'data-tex': ''}))
        elif part:
            el.append(part)
    return el


def add_table(doc, case, item):
    column = int(case.get('data-column', '0'))
    rows = [int(i) for i in case.get('data-rows', '').split()]
    headings, values = column_data(item.get('rows'), column, rows, case.get('data-metric'), case.get('data-dataset'))
    table = element(doc, 'table')
    table.append(result_text(doc, 'caption', display_heading(' · '.join(headings))))
    head = element(doc, 'thead')
    line = element(doc, 'tr')
    for label in ('原表方法 / 条件', '报告值', '较上一行'):
        line.append(element(doc, 'th', label, scope='col'))
    head.append(line)
    table.append(head)
    body = element(doc, 'tbody')
    for i, (name, score, unit) in enumerate(values):
        line = element(doc, 'tr')
        line.append(result_text(doc, 'th', name, scope='row'))
        line.append(element(doc, 'td', f'{score:f}{unit}'))
        diff = '—' if not i else f'{score - values[i - 1][1]:+f}' + (' 个百分点' if unit else '')
        line.append(element(doc, 'td', diff))
        body.append(line)
    table.append(body)
    case.insert(0, table)
    return (case['data-source'], column, tuple(sorted(rows)))


def add_comparison(doc, group, entries):
    cases = group.find_all('div', attrs={'data-case': True}, recursive=False)
    require(len(cases) >= 2, 'data-compare 至少需要两个直接子项 data-case')
    labels, sources = set(), set()
    for case in cases:
        label = case['data-case'].strip()
        require(label and label not in labels and case.p and evidence.clean(case.p), '对照项必须有独立名称及解释')
        key = case.get('data-source')
        require(key in entries, f'{label} 的来源 ID 无效：{key}')
        item = entries[key]
        if case.has_attr('data-quote'):
            quote = ' '.join(case['data-quote'].split())
            require(not case.has_attr('data-column') and not case.has_attr('data-rows'), '原文片段与表格行列须分开填写')
            require(len(quote) >= 8 and quote in item['text'], f'{key} 找不到声明的连续原文片段')
            case.insert(0, result_text(doc, 'blockquote', quote))
            identity = (key, quote)
        else:
            identity = add_table(doc, case, item)
        require(identity not in sources, f'{label} 与其他选项重复引用同一组数据')
        labels.add(label)
        sources.add(identity)
        case.insert(0, element(doc, 'h3', label))


def add_references(doc, entries):
    for node in doc.select('[data-source]'):
        key = node['data-source']
        require(key in entries, f'未知原文位置：{key}')
        item = entries[key]
        location = source_label(key)
        if 'data-column' in node.attrs:
            location += f" · 第 {node['data-column']} 列 · 第 {node['data-rows'].replace(' ', '、')} 行"
        ref = element(doc, 'details', **{'class': 'paper-reference'})
        ref.append(element(doc, 'summary', f'原文 · {location}'))
        ref.append(element(doc, 'p', item.get('caption', item['text']), lang='en'))
        if 'data-column' in node.attrs and 'rows' in item:
            col = int(node['data-column']) - 1
            for row in node['data-rows'].split():
                cells = item['rows'][int(row) - 1]
                ref.append(element(doc, 'small', f'第 {row} 行 · {cells[0]}：{cells[col]}'))
        ref.append(element(doc, 'a', '打开论文对应位置 ↗', href=item['url'], target='_blank', rel='noopener noreferrer'))
        if node.name == 'figure' and node.figcaption:
            node.figcaption.append(ref)
        elif node.name in {'div', 'figure', 'section', 'li', 'figcaption'}:
            node.append(ref)
        else:
            node.insert_after(ref)


def source_label(key):
    page = re.fullmatch(r'P(\d+)', key)
    if page:
        return f'PDF 第 {page[1]} 页'
    marker = re.search(r'(?:^|\.)([FTE])(\d+)$', key)
    if marker:
        return {'F': '图', 'T': '表', 'E': '式'}[marker[1]] + ' ' + marker[2]
    section = re.match(r'S(\d+)(?:\.SS(\d+))?', key)
    if section:
        return '§' + '.'.join(n for n in section.groups() if n and n != '0')
    return key


def add_figures(doc, pid, entries, standalone):
    figures = doc.select('figure[data-original]')
    available = {k for k, v in entries.items() if 'image' in v}
    minimum = minimum_originals(pid, len(available))
    require(len({f['data-original'] for f in figures}) == len(figures), '同一张论文原图只能引用一次')
    require(len(figures) >= minimum, f'请在相关论点旁引用至少 {minimum} 张不同的可用原图')
    for fig in figures:
        key = fig['data-original']
        require(key in available, f'{key} 缺少可用原图')
        require(fig.find_parent('section', id=['problem', 'mechanism', 'design', 'results', 'limits']), '原图需要放在相关章节')
        require(fig.figcaption and evidence.clean(fig.figcaption), f'{key} 需要就近讲解')
        item = entries[key]
        src = evidence.original(pid, key, item)
        if standalone:
            path = evidence.ROOT / Path(src).relative_to('..')
            src = f'data:{mimetypes.guess_type(path)[0]};base64,' + base64.b64encode(path.read_bytes()).decode('ascii')
        img = element(doc, 'img', src=src, alt=evidence.clean(fig.figcaption))
        if pid.startswith('doi-'):
            require(not fig.find_parent(attrs={'data-case': True}) and not fig.find_parent(attrs={'data-step': True}),
                    '原图请放在切换区外，随正文展示')
            img['width'], img['height'] = str(item['width']), str(item['height'])
            credit = element(doc, 'small', item['credit'] + ' · ', **{'class': 'figure-credit'})
            credit.append(element(doc, 'a', '论文原图', href=item['url'], target='_blank', rel='noopener noreferrer'))
            credit.append(' · ')
            license_name = item['license'].split('/')[-3].upper()
            credit.append(element(doc, 'a', f'CC {license_name} 4.0', href=item['license'], target='_blank', rel='license noopener noreferrer'))
            credit.append(' · 原图未修改')
            fig.figcaption.append(credit)
        fig['data-source'] = key
        if standalone:
            fig.insert(0, img)
        else:
            link = element(doc, 'a', href=src, target='_blank', rel='noopener')
            link.append(img)
            fig.insert(0, link)


LESSON = (
    ('problem', 'background', '任务'), ('design', 'intuition', '案例'),
    ('mechanism', 'mechanism', '机制'), ('results', 'evidence', '实验'),
    ('limits', 'limitations', '局限'), ('remember', 'quiz', '测验'),
)


def validate_lesson(doc):
    sections = doc.select('main > section')
    require([(s.get('id'), s.get('data-explain-role')) for s in sections] == [(i, r) for i, r, _ in LESSON],
            '请按 OpenPaper 规范设置任务、案例、机制、实验、局限和测验的 id 与 data-explain-role')
    for section in sections:
        require(section.h2 and evidence.clean(section.h2) and section.select_one('[data-source], [data-original]'),
                f"{section['id']} 需要小标题和原文依据")
    require(doc.select_one('header .meta[data-source]') and doc.select_one('header .eyebrow'), '请提供题录与导读出处')
    require(not doc.nav, '课程目录由渲染器生成')
    steps = doc.select('#design div[data-replay][data-source] > div[data-step]')
    require(len(doc.select('[data-replay]')) == 1 and len({s['data-step'].strip() for s in steps}) == len(steps) >= 2,
            '案例需要一个带出处的回放组件及至少两个不同的步骤')
    for step in steps:
        require(step['data-step'].strip() and step.strong and evidence.clean(step.strong) and step.p and evidence.clean(step.p),
                '每个回放步骤需要操作名、可观察结果及解释')
    questions = doc.select('#remember div[data-quiz-question][data-source]')
    require(len(questions) == len(doc.select('[data-quiz-question]')) == 5, '测验需要五道注明出处的单选题')
    for q in questions:
        choices = q.find_all('button', recursive=False)
        feedback = q.select_one('p.feedback')
        require(q.h3 and evidence.clean(q.h3) and feedback and evidence.clean(feedback), '题目需要问题和答案解释')
        require(3 <= len(choices) <= 4 and len({evidence.clean(c) for c in choices if evidence.clean(c)}) == len(choices),
                '每题提供三个或四个不同的选项')
        require(sum(b.has_attr('data-correct') for b in choices) == 1, '每题仅标注一个正确选项')
    require(len({evidence.clean(q.h3) for q in questions}) == 5, '题目不能重复')


def add_lesson(doc):
    nav = element(doc, 'nav', **{'class': 'toc', 'aria-label': '课程目录'})
    for i, (sid, _, title) in enumerate(LESSON, 1):
        section = doc.find('section', id=sid)
        nav.append(element(doc, 'a', f'{i:02} {title}', href=f'#{sid}'))
        section.insert(0, element(doc, 'div', f'{i:02}　/　{title}', **{'class': 'tag'}))
    doc.header.append(nav)
    diagram = doc.select_one('#mechanism figure svg:has(g.ve-n)')
    for i, (node, number) in enumerate(zip(diagram.select('g.ve-n'), doc.select('#mechanism .stage-list .stage-num'), strict=True), 1):
        step = number.find_parent('li')
        require(step, '每个阶段说明都需要一个列表项')
        node['data-ref'] = step['data-ref'] = f'stage-{i}'
        step['tabindex'] = '0'
    for i, question in enumerate(doc.select('[data-quiz-question]'), 1):
        question.h3.insert(0, f'{i}. ')
        feedback = question.select_one('.feedback')
        feedback['hidden'] = ''
        feedback['aria-live'] = 'polite'
    for frame in doc.select('.frame'):
        frame['tabindex'] = '0'
        frame['role'] = 'region'
        frame['aria-label'] = '原创图解，可左右滚动查看'


def validate_formulas(doc):
    hint = '独立公式使用 <pre data-tex>，行内公式使用 <span data-tex>，只填写不含定界符的 LaTeX'
    for node in doc.find_all(True):
        require(not any(re.match(r'data-tex[^a-z]', attr) for attr in node.attrs), hint)
        if node.has_attr('data-tex'):
            require(node.name in ('pre', 'span') and node.get('data-tex') == '', hint)
            require(not node.find(True) and node.get_text(strip=True) and not TEX_DELIMITERS.search(node.get_text()), hint)
    for raw in doc.find_all(string=True):
        if raw.find_parent(['code', 'samp', 'kbd']) or raw.find_parent(attrs={'data-tex': True}):
            continue
        require(not TEX_SYNTAX.search(raw) and not TEX_DELIMITERS.search(raw), f'{hint}：{raw.strip()[:70]}')


def validate_document(doc):
    validate_formulas(doc)
    require(doc.html and doc.html.get('data-reading') == evidence.PROFILE, '缺少 OpenPaper 图解标识')
    require(not doc.select_one('script,style,iframe,object,embed,base,img,ve-bars,[data-value],meta[http-equiv],link:not([data-ve-kit])'), '源稿含有不允许的外部资源、样式、脚本或自填实验值')
    for node in doc.find_all(True):
        for attr, value in node.attrs.items():
            require(not attr.startswith('on') and not attr.endswith('src'), '禁止内联事件和外部资源')
            if attr.endswith('href'):
                require(value.startswith(('#', 'https://', '../index.html#paper-')) or (node.name == 'link' and value == 'kit.css'), '链接地址无效')
    require(doc.select_one('header h1') and doc.select_one('header p.lead') and evidence.clean(doc.select_one('header p.lead')), '页头缺少标题或核心结论')
    validate_lesson(doc)
    figures = [f for f in doc.select('#mechanism figure') if f.select_one('svg g.ve-n') and f.select_one('svg .ve-e')]
    require(len(figures) >= 2 and all(f.select_one('figcaption[data-source]') for f in figures), '请在机制章节提供有出处的原创机制图与方法对比图')
    steps = doc.select('#mechanism .stage-list .stage-num')
    badges = figures[0].select('svg .stage-badge text')
    expected = [str(i + 1) for i in range(len(figures[0].select('svg g.ve-n')))]
    require([evidence.clean(n) for n in steps] == [evidence.clean(n) for n in badges] == expected, '机制图编号与阶段说明必须依次对应')
    require(not doc.select_one('#figures'), '请把论文原图放在对应的论点旁')

    require(doc.select_one('#results figure[data-compare]'), '缺少可切换的实验对照')
    require(doc.select_one('#results div[data-ablation][data-source] p'), '请分析消融实验或明确缺少哪些对照')
    deployment = doc.select_one('#limits div[data-deployment][data-source]')
    require(deployment and len(deployment.select('p')) >= 2, '工程应用需要说明成本、条件与风险')
    for node in doc.select('header h1, header .lead, main p, main h2, main h3, main button, main strong, figcaption'):
        text = evidence.clean(node)
        require(not manual_score(text), f'分数请通过对应原表行列展示，正文和图注说明条件与结论：{text[:80]}')


def compile_page(source: str, *, standalone=False) -> str:
    doc = BeautifulSoup(source, 'html.parser')
    validate_document(doc)
    pid = evidence.header_key(doc)
    if pid.startswith('doi-'):
        proof = evidence.publication_proof(pid)
        entries = evidence.publication_entries(pid, proof)
        if any('image' in entry for entry in entries.values()):
            sources = {node['data-source'] for node in doc.select('main [data-source]')}
            require(len(sources.intersection(proof['entries'])) >= 4, '图注以外还需要四处不同的正文依据')
            require(all(node['data-source'] in proof['entries'] for node in doc.select('[data-case][data-source]')),
                    '实验对照需要引用论文正文')
        doc.header.append(element(doc, 'p', '解读依据：' + proof['version']))
    else:
        entries = evidence.load(pid)
    for group in doc.select('figure[data-compare]'):
        add_comparison(doc, group, entries)
    add_figures(doc, pid, entries, standalone)
    format_subscripts(doc)
    add_references(doc, entries)
    add_lesson(doc)
    if standalone:
        for link in doc.select('a[href^="../index.html#paper-"]'):
            link['href'] = 'https://cell-ai-research.pages.dev/' + link['href'].removeprefix('../')
    return str(doc)


if __name__ == '__main__':
    print(compile_page(sys.stdin.read(), standalone='--standalone' in sys.argv))
