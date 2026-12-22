import re

# 一个图解可以涉及多项应用。顺序同时用于筛选按钮和图解标签。
APPLICATIONS = {
    'organoid': '类器官',
    'tumor-sphere': '肿瘤球',
    'scratch': '划痕',
    'confluence': '汇合度',
    'eb': 'EB 球',
    'spheroid': '其他细胞球',
    'clone': '克隆形成',
    'drug': '药敏分析',
    'count': '细胞计数',
    'viability': '细胞活率',
    'segmentation': '细胞分割',
    'tracking': '迁移与追踪',
    'fluorescence': '荧光分析',
    'transfection': '转染效率',
    'phenotype': '细胞表型',
    'mitochondria': '线粒体',
    'transwell': 'Transwell',
    'plaque': '空斑计数',
}

# 增补目录中的组合主题只作为检索词，具体应用取自该篇题名、导语和应用字段。
APPLICATION_TOPICS = {
    '类器官', '肿瘤球与细胞球', '划痕与细胞迁移', '汇合度与形态监测',
    'EB 球与发育评估', '克隆形成与单克隆分析', '细胞计数、活率与荧光',
}

ORGANOID = r'(?<![头尾该每各这哪几数0-9一二三四五六七八九十])类器官|\b(?:organoids?|tumou?roids?)\b'
TUMOR = (r'肿瘤细胞球|癌细胞球|瘤球|'
         r'\b(?:tumou?r|cancer|glioblastoma|carcinoma)[ -]*(?:cell[ -]*)?sph(?:ere|eroid)s?\b')
EB = r'EB\s*球|拟胚体|胚状体|胚样体|\bembryoid[ -]bod(?:y|ies)\b'
SCRATCH = r'划痕|\bscratch[ -](?:assays?|wounds?)\b|\bwound[ -](?:healing|closure)[ -](?:assays?|quantification)\b'
CONFLUENCE = r'(?<!伤口)(?<!划痕)汇合度|细胞融合度|(?<!wound )\bconfluenc[ey]\b'

PATTERNS = {
    'organoid': ORGANOID,
    'tumor-sphere': TUMOR,
    'scratch': SCRATCH,
    'confluence': CONFLUENCE,
    'eb': EB,
    'spheroid': r'细胞球|\bspheroids?\b',
    'clone': r'克隆形成|细胞克隆|单克隆性|单克隆来源|\b(?:clonogenic|monoclonality|cell colon(?:y|ies))\b',
    'drug': r'药敏|药效分析|药物(?:敏感|反应|响应|筛选)|\bdrug[ -](?:responses?|sensitivity|screening)\b',
    'count': (r'细胞(?:自动|分割与|检测与|分割和|检测和)?计数|\bcell[ -](?:(?:segmentation|detection) and )?counting\b|'
              r'\bcounting (?:of )?(?:individual |single )?cells\b'),
    'viability': r'活率|细胞活力|细胞存活|细胞毒性|台盼蓝|\b(?:viability|viable|dead cells|live/dead|trypan blue|AO/PI)\b',
    'segmentation': (r'(?<!上游)细胞(?:实例|三维|显微图像|图像|自动|轮廓)?分割|\bcell[ -](?:instance |image )?segmentation\b|'
                     r'\bsegment(?:ing|ation of) (?:individual |single |overlapping )?cells\b'),
    'tracking': (r'迁移速度|(?:细胞|类器官|球体|细胞球|肿瘤球)(?:检测与|分割与|自动|纵向|单体)?(?:追踪|跟踪|迁移)|'
                 r'\b(?:cell|organoid|spheroid)[ -](?:tracking|tracker|migration)\b|\btracking (?:of )?(?:single )?cells\b'),
    'fluorescence': (r'荧光(?:强度|面积|定量|悬浮细胞|体数据|活率|分析)|多通道荧光|'
                     r'\bfluorescence (?:intensity|quantification|analysis|area)\b'),
    'transfection': r'转染效率|\btransfection efficiency\b',
    'phenotype': r'细胞表型|\bcell(?:ular)?[ -](?:phenotyp\w*|painting)\b',
    'mitochondria': r'线粒体|\bmitochondri(?:a|al|on)\b',
    'transwell': r'\btranswell\b',
    'plaque': r'空斑计数|\bplaque counting\b',
}

# 摘要只补充具体测量任务和评测数据集，减少背景介绍引入的误归类。
ABSTRACT_PATTERNS = {
    'organoid': (rf'(?:{ORGANOID})\s*(?:图像)?(?:数据集|分割|追踪|检测|计数)|'
                 r'\borganoid (?:image |instance )?(?:datasets?|segmentation|tracking|detection|counting)\b'),
    'tumor-sphere': TUMOR,
    'scratch': SCRATCH,
    'confluence': CONFLUENCE,
    'eb': EB,
    'count': r'细胞计数(?:网络|基准|模型|任务)|进行细胞计数|计数活细胞|\bcell counting (?:benchmark|dataset|model|task)\b',
    'segmentation': r'\bcell (?:instance )?segmentation\b|细胞实例分割与表型|(?:重叠|胶质|全景)细胞分割',
    'drug': r'\bdrug sensitivity experiments\b|药敏实验',
    'phenotype': r'细胞实例分割与表型|细胞表型分析|\bCell Painting (?:dataset|profiles?)\b',
}

# 正文或图表中说明的应用，按 DOI 或 arXiv 基本编号补充。
FULLTEXT_APPLICATIONS = {
    '10.1038/s41598-026-37526-7': ('eb', 'tumor-sphere', 'fluorescence'),  # OrganoSeg2
    '10.64898/2026.08.25.746907': ('organoid', 'tumor-sphere'),  # FOCUS-3D 图 3E
    '10.64898/2026.11.04.764279': ('tumor-sphere', 'drug'),  # Organotchi 乳腺癌细胞球
    '10.1063/5.0333152': ('tumor-sphere',),  # 乳腺细胞球侵袭模型
    '10.1038/s41598-026-65972-w': ('tumor-sphere',),  # FaDu
    '10.1007/s44164-026-00139-5': ('tumor-sphere',),  # MDA-MB-231
    '10.1016/j.xpro.2026.104616': ('tumor-sphere',),  # TRACEQC
    '10.1016/j.ymeth.2026.04.015': ('fluorescence',),  # TEAMSTER
    '10.1109/isbi61048.2026.11515532': ('fluorescence', 'viability'),  # NOA
    '2607.09166': ('organoid',),  # COAST 肺类器官数据集
    '2605.03053': ('spheroid',),  # 多能干细胞球
    '2601.17703': ('count', 'segmentation'),  # 重叠红细胞分割与计数
    '2601.17032': ('count', 'segmentation'),  # 红细胞形态分类计数
}


def applications_for(paper: dict, headline: str, lead: str, translated_abstract: str = '') -> list[str]:
    publication = paper.get('publication') or {}
    title = '\n'.join([paper['title'], headline, publication.get('application') or '', lead])
    abstract = '\n'.join([paper.get('abstract') or '', translated_abstract or ''])
    found = {key for key, pattern in PATTERNS.items() if re.search(pattern, title, re.I)}
    found.update(key for key, pattern in ABSTRACT_PATTERNS.items() if re.search(pattern, abstract, re.I))
    tasks = paper.get('task_type') or []
    if publication.get('topic') == '类器官' or 'organoid_analysis' in tasks or 'organoid' in tasks:
        found.add('organoid')
    doi = publication.get('doi') or (paper.get('paper_id') or '').removeprefix('doi:')
    found.update(FULLTEXT_APPLICATIONS.get(doi.lower(), ()))
    arxiv = (paper.get('arxiv_id') or '').partition('v')[0]
    found.update(FULLTEXT_APPLICATIONS.get(arxiv, ()))
    if 'organoid' in found and re.search(r'追踪|跟踪|\btracking\b', title, re.I):
        found.add('tracking')
    if found.intersection({'viability', 'segmentation', 'count'}) and re.search(r'荧光显微|fluorescence microscop', title, re.I):
        found.add('fluorescence')
    if 'tumor-sphere' in found:
        found.discard('spheroid')
    return [key for key in APPLICATIONS if key in found]


def application_methods(paper: dict, headline: str, apps: list[str]) -> list[str]:
    # 部分图解的题栏只标注研究对象，补齐题名和应用记录中明确给出的方法。
    if not apps:
        return []
    application = (paper.get('publication') or {}).get('application') or ''
    text = f'{headline} {application}'.replace('跟踪', '追踪')
    return [method for method in ('分割', '检测', '分类', '追踪')
            if method in text or (method == '分割' and 'segmentation' in apps)]
