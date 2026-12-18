import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tools import add_paper_figures, pmc_figures


# Galante 等，WoundPy，10.3389/fcell.2026.1919916，CC BY 4.0。
# PMC13590394.1 的 JATS 节选，保留图 5、许可、作者姓名及三个正文引用。
PID = 'doi-47d6154c852737eaf7987f08'
VERSION = 'PMC13590394.1'
PAGE = 'https://pmc.ncbi.nlm.nih.gov/articles/PMC13590394/'
XML = '''<article xmlns:ali="http://www.niso.org/schemas/ali/1.0/" xmlns:xlink="http://www.w3.org/1999/xlink">
<front><article-meta>
<article-id pub-id-type="pmcid">PMC13590394</article-id>
<article-id pub-id-type="pmcid-ver">PMC13590394.1</article-id>
<article-id pub-id-type="doi">10.3389/fcell.2026.1919916</article-id>
<contrib-group><contrib contrib-type="author"><name name-style="western"><surname>Galante</surname><given-names initials="E">E.</given-names></name></contrib></contrib-group>
<permissions><copyright-statement>Copyright © 2026 Galante, Bizzarri, Monti and Lentini.</copyright-statement>
<license><ali:license_ref specific-use="textmining" content-type="ccbylicense" start_date="2026-09-07">https://creativecommons.org/licenses/by/4.0/</ali:license_ref>
<license-p>This is an open-access article distributed under the terms of the <ext-link ext-link-type="uri" xlink:href="https://creativecommons.org/licenses/by/4.0/">Creative Commons Attribution License (CC BY)</ext-link>. The use, distribution or reproduction in other forums is permitted, provided the original author(s) and the copyright owner(s) are credited and that the original publication in this journal is cited, in accordance with accepted academic practice. No use, distribution or reproduction is permitted which does not comply with these terms.</license-p></license></permissions>
</article-meta></front><body>
<p>The Binary Masks outputs provide the binary masks resulting from ROI detection, as well as their (eventual) post-alignment merged versions (see <xref rid="s11" ref-type="sec">Supplementary Figure S2A</xref>).</p>
<p>The Annotated Images outputs provide images with wound contours overlayed as defined during ROI detection, along with annotations of the mean vertical wound fronts and their respective widths on each image (see <xref rid="s11" ref-type="sec">Supplementary Figure S2B</xref>).</p>
<fig position="float" id="F5" orientation="portrait"><label>FIGURE 5</label><caption><p>The three ROIs compared are detected on the same image using WoundPy <bold>(A)</bold> and ImageJ with two different methods: user-defined parameters <bold>(B)</bold> and default settings <bold>(C)</bold>. ImageJ’s systematic underestimation during the operation is visualized.</p></caption><graphic position="float" orientation="portrait" xlink:href="fcell-14-1919916-g005.webp"><alt-text content-type="machine-generated">Three microscope images labeled A, B, and C show cell monolayers with wound gaps; each image features an irregular edge highlighted by a line, yellow in panel A and blue in panels B and C, delineating the cell-free area against the cell-covered area.</alt-text></graphic></fig>
<p>Future developments of the tool will aim to potentially integrate pre-trained lightweight neural networks to enhance segmentation robustness in high-noise conditions.</p>
</body></article>'''


def proof():
    body = ET.fromstring(XML).find('body')
    assert body is not None
    locations = [('B37', 's3-2-3'), ('B39', 's3-2-3'), ('B46', 'F5'), ('B57', 's4')]
    entries = {k: {'text': ''.join(node.itertext()), 'url': PAGE + '#' + anchor}
               for (k, anchor), node in zip(locations, body, strict=True)}
    return {'doi': '10.3389/fcell.2026.1919916', 'url': PAGE, 'version': 'PMC 正文', 'entries': entries}


def test_pmc_webp_matches_caption_and_original_version():
    figures = pmc_figures.article_figures(proof(), VERSION, XML)
    assert list(figures) == ['F5']
    item = figures['F5']
    assert item['url'] == PAGE + '#F5'
    assert item['image'] == 'https://pmc-oa-opendata.s3.amazonaws.com/PMC13590394.1/fcell-14-1919916-g005.webp'
    assert item['license'] == 'https://creativecommons.org/licenses/by/4.0/'
    assert 'Galante' in item['credit'] and 'Lentini' in item['credit']
    assert item['text'].startswith('The three ROIs') and 'Three microscope images' not in item['text']
    with pytest.raises(ValueError, match='doi'):
        pmc_figures.article_figures({**proof(), 'doi': '10.1038/s41597-026-08975-6'}, VERSION, XML)
    with pytest.raises(ValueError, match='版本'):
        pmc_figures.article_figures(proof(), VERSION, XML, imported_version='PMC13399087.2')
    other = proof()
    other['entries'].pop('B57')
    with pytest.raises(ValueError, match='正文'):
        pmc_figures.article_figures(other, VERSION, XML)
    other = proof()
    other['entries']['B46']['text'] = other['entries']['B39']['text']
    assert not pmc_figures.article_figures(other, VERSION, XML)


def test_pmc_requires_reuse_rights_and_matching_anchors():
    assert pmc_figures.article_id({**proof(), 'version': 'PMC 作者接受稿'}) is None
    other = proof()
    other['entries'].pop('B46')
    assert not pmc_figures.article_figures(other, VERSION, XML)
    doc = ET.fromstring(XML)
    node = doc.find('./front/article-meta/permissions/license')
    assert node is not None
    declaration = node.find('license-p')
    assert declaration is not None
    link = declaration.find('ext-link')
    assert link is not None
    for title in ('Creative Commons Attribution 3.0', 'Creative Commons Attribution-NonCommercial-NoDerivatives 4.0'):
        link.text = title
        assert not pmc_figures.article_figures(proof(), VERSION, ET.tostring(doc))
    link.text = 'Creative Commons Attribution License (CC BY)'
    link.set(pmc_figures.HREF, 'https://creativecommons.org/licenses/by-nc-nd/4.0/')
    assert not pmc_figures.article_figures(proof(), VERSION, ET.tostring(doc))
    node.remove(declaration)
    assert not pmc_figures.article_figures(proof(), VERSION, ET.tostring(doc))


def test_pmc_identifies_omitted_image_even_without_figure_tag(tmp_path: Path):
    store = tmp_path / 'data/explainers/evidence/figures'
    store.mkdir(parents=True)
    page = tmp_path / f'{PID}.html'
    page.write_text('<h2>把错开的伤口摆正</h2>', encoding='utf-8')
    folder = tmp_path / 'data/figures'
    assert not add_paper_figures.needs_figure_repair(PID, page, folder)
    assert not add_paper_figures.has_figure_section(page.read_text(encoding='utf-8'))
    figures = pmc_figures.article_figures(proof(), VERSION, XML)
    (store / f'{PID}.json').write_text(json.dumps({'figures': figures}), encoding='utf-8')
    assert add_paper_figures.needs_figure_repair(PID, page, folder)
