from copy import copy

import pytest
from bs4 import BeautifulSoup

from tools import hybrid_reading, nature_figures


# Scientific Data 10.1038/s41597-026-08975-6，PDF 第 13 页、文章页与原图页的对应内容。
PROOF = {
    'doi': '10.1038/s41597-026-08975-6',
    'url': 'https://www.nature.com/articles/s41597-026-08975-6_reference.pdf',
    'entries': {'P13': {'text': 'Fig. 3 File structure and organization of OrganoidBench.'}},
}
ARTICLE = '''
<link href="https://www.nature.com/articles/s41597-026-08975-6" rel="canonical"/>
<meta content="10.1038/s41597-026-08975-6" name="citation_doi"/>
<meta content="2026 The Author(s)" name="dc.rights"/>
<a data-test="download-pdf" href="/articles/s41597-026-08975-6_reference.pdf">Download PDF</a>
<article>
<a data-test="author-name" href="#auth-Denghui-Liu-Aff1-Aff2">Denghui Liu</a>
<figure>
<figcaption><b data-test="figure-caption-text" id="Fig3"><span>Fig. 3</span></b></figcaption>
<div data-test="bottom-caption" id="figure-3-desc"><p>File structure and organization of OrganoidBench.</p></div>
<a data-test="article-link" href="/articles/s41597-026-08975-6/figures/3"><span>Full size image</span></a>
</figure>
<div id="rightslink-content"><a href="http://creativecommons.org/licenses/by-nc-nd/4.0/" rel="license">http://creativecommons.org/licenses/by-nc-nd/4.0/</a></div>
</article>'''
FIGURE = '''<figure>
<a data-test="back-link" href="/articles/s41597-026-08975-6#Fig3"><span>Back to article page</span></a>
<img alt="Fig. 3" aria-describedby="figure-3-desc" height="1446" src="//media.springernature.com/full/springer-static/image/art%3A10.1038%2Fs41597-026-08975-6/MediaObjects/41597_2026_8975_Fig3_HTML.png" width="947"/>
<div data-test="bottom-caption" id="figure-3-desc"><p>File structure and organization of OrganoidBench.</p></div>
</figure>'''


def test_figure_identity_and_credit():
    article = BeautifulSoup(ARTICLE, 'html.parser')
    figures = nature_figures.article_figures(article, PROOF)
    assert list(figures) == ['F3']
    item = figures['F3']
    assert item['url'] == 'https://www.nature.com/articles/s41597-026-08975-6/figures/3'
    assert item['license'] == 'https://creativecommons.org/licenses/by-nc-nd/4.0/'
    assert 'Denghui Liu' in item['credit']
    detail = BeautifulSoup(FIGURE, 'html.parser')
    url = nature_figures.figure_image(detail, PROOF, 'F3', item)
    assert url == 'https:' + detail.img['src']
    with pytest.raises(ValueError, match='高清原图地址'):
        nature_figures.check_image_url(PROOF['doi'], 'F2', url)
    with pytest.raises(ValueError, match='图号'):
        nature_figures.figure_image(detail, PROOF, 'F2', item)
    with pytest.raises(ValueError, match='图注'):
        nature_figures.check_captions(PROOF, {'F2': item})


def test_figure_requires_article_version_and_license():
    article = BeautifulSoup(ARTICLE, 'html.parser')
    article.select_one('[rel=license]').decompose()
    assert nature_figures.article_figures(article, PROOF) == {}
    article.select_one('[data-test=download-pdf]').decompose()
    with pytest.raises(ValueError, match='论文版本'):
        nature_figures.article_figures(article, PROOF)
    with pytest.raises(ValueError, match='DOI'):
        nature_figures.article_url({**PROOF, 'doi': '10.1038/s41598-026-72666-w'})


def test_in_press_pdf_page_without_figure_gallery():
    proof = {'doi': '10.1038/s41746-026-03122-2',
             'url': 'https://www.nature.com/articles/s41746-026-03122-2_reference.pdf'}
    article = BeautifulSoup('''
        <link href="https://www.nature.com/articles/s41746-026-03122-2.pdf" rel="canonical"/>
        <meta content="https://www.nature.com/articles/s41746-026-03122-2.pdf" name="citation_pdf_url"/>
        <meta content="10.1038/s41746-026-03122-2" name="citation_doi"/>
        <a data-test="download-pdf" href="/articles/s41746-026-03122-2_reference.pdf">Download PDF</a>
        ''', 'html.parser')
    assert nature_figures.article_figures(article, proof) == {}
    other = BeautifulSoup(ARTICLE, 'html.parser')
    for extra in [other.figure, other.select_one('[data-test=download-pdf]'), other.select_one('meta[name=citation_doi]')]:
        changed = copy(article)
        changed.append(copy(extra))
        with pytest.raises(ValueError, match='论文版本'):
            nature_figures.article_figures(changed, proof)
    for tag in article.select('link, meta, a'):
        changed = copy(article)
        changed.find(tag.name, attrs=tag.attrs).decompose()
        with pytest.raises(ValueError, match='论文版本'):
            nature_figures.article_figures(changed, proof)


def test_originals_must_be_visible_unique_and_explained():
    doc = BeautifulSoup('''<section id="design"><figure data-original="F3">
        <figcaption>原图 3 · 怎样找到对应的标注？</figcaption></figure></section>''', 'html.parser')
    key = 'doi-921f75d8bc62ca1676ef2563'
    originals = {f'F{number}': {'image': f'https://media.springernature.com/full/springer-static/image/'
                               f'art%3A10.1038%2Fs41597-026-08975-6/MediaObjects/41597_2026_8975_Fig{number}_HTML.png'}
                 for number in range(1, 9)}
    with pytest.raises(ValueError, match='至少 4 张'):
        hybrid_reading.add_figures(doc, key, originals, False)
    doc.section.append(copy(doc.figure))
    with pytest.raises(ValueError, match='只能引用一次'):
        hybrid_reading.add_figures(doc, key, originals, False)
    doc.figure.decompose()
    doc.figcaption.decompose()
    with pytest.raises(ValueError, match='就近讲解'):
        hybrid_reading.add_figures(doc, key, {'F3': originals['F3']}, False)


def test_cached_original_conflict_preserves_both_files(tmp_path):
    path = tmp_path / 'article.html'
    nature_figures.store_new(path, ARTICLE.encode())
    nature_figures.store_new(path, ARTICLE.encode())
    with pytest.raises(FileExistsError):
        nature_figures.store_new(path, FIGURE.encode())
    assert path.read_text(encoding='utf-8') == ARTICLE
    assert list(tmp_path.iterdir()) == [path]
