import hashlib
import json
import sqlite3
from zipfile import ZipFile

from ekg.link_extract import RawLinks, extract_links, VERIFICATION
from ekg.model import KGStore
from ekg.rdf_build import RDFBuilder, EK


def test_link_extraction_and_verification(tmp_path):
    base = 'https://www.beyng.com/pages/'
    urls = [base + x for x in ['en/A/A.001.html', 'en/A/A.002.html', 'en/B/B.155.html', 'de/C/C.002.html']]
    html = f'''<p>2. Ibid., <a href="{urls[2]}#foot">155</a>.</p>
    <span>[<a href="{urls[3]}" target="_de" title="C">2</a>]</span>
    <a href="{urls[1]}">Next</a><a href="{urls[2]}">Reload</a>
    <p><a href="{urls[2]}">See also</a></p>
    <p><a href="https://www.beyng.is/pages/de/C/C.002.html">2</a></p>'''.encode()
    z = tmp_path/'raw.zip'; db = tmp_path/'crawl.db'; m = tmp_path/'manifest.json'
    with ZipFile(z, 'w') as f:
        f.writestr('raw/a.html', html)
    m.write_text(json.dumps([dict(url=urls[0], raw_path='a.html', sha256=hashlib.sha256(html).hexdigest(), format='html')]))
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE pages(url TEXT)'); c.execute('CREATE TABLE links(src TEXT,dst TEXT)')
        c.executemany('INSERT INTO pages VALUES (?)', [(u,) for u in urls])
        c.executemany('INSERT INTO links VALUES (?,?)', [(urls[0],u) for u in urls[1:]]+[(urls[0], 'https://www.beyng.is/pages/de/C/C.002.html')])
    st = KGStore()
    for i,u in enumerate(urls):
        st.entity(f'p{i}', 'WebPage', u, u)
    for p,t in [('A','Translation'),('B','Publication'),('C','Publication')]:
        st.entity(p,t,p,urls[0])
    for i,p in enumerate(['A','A','B','C']):
        st.fact(f'p{i}','ek:pageOf',p,url=urls[i],evidence=urls[i],verification='url',method='det:url')
    st.fact('A','ek:translationOf','C',url=urls[0],evidence='C',verification='exact',method='test')
    with RawLinks(m,z,db) as r:
        report = extract_links(st,r,tmp_path/'audit.jsonl')
        assert not report['errors']
        assert report['counts']['mirror_review'] == 1
        assert report['counts']['technical'] == 1
        triples = {(f['subject'],f['predicate'],f['object']) for f in st.facts.values()}
        for pred,obj in [('citesPage','p2'),('cites','B'),('correspondsTo','p3'),('nextPage','p1'),('linksTo','p2')]:
            assert ('p0','ek:'+pred,obj) in triples
        for f in st.facts.values():
            for ev in f['evidence']:
                if ev['verification']==VERIFICATION:
                    assert r.verify(ev['url'],ev['text'])
                    assert not r.verify(ev['url'],ev['text']+'changed')
        assert not st.validate()[1]
    st.dump(tmp_path/'kg')
    b=RDFBuilder(tmp_path/'kg'); b.add_entities(); b.add_facts()
    assert len(list(b.kg.triples((None, EK.citesPage, None)))) == 1
    assert len(list(b.prov.triples((None, EK.verification, None)))) > 0


def test_crawl_url():
    from ekg.link_extract import crawl_url
    assert crawl_url('http://beyng.com/a/index.html#4') == 'https://www.beyng.com/a/'
    assert crawl_url('https://www.beyng.is/a.html#4') == 'https://www.beyng.is/a.html'
    assert crawl_url('mailto:x@y') is None
