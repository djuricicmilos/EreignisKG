"""Testovi bez Claude API-ja.  Pokretanje:  python -m pytest -q

Poslednji test simulira odgovor modela (ručno napisan, NIJE stvarni izlaz Claude-a) da bi se proverilo
da validacija prihvata dokaze koji postoje u dokumentu i odbacuje izmišljene.
"""
import json

import pytest

from ekg import config, llm_extract
from ekg.deterministic import parse_names, parse_signature
from ekg.model import KGStore, norm_ga, read_pages
from ekg.textnorm import PageText


def test_norm_ga():
    assert norm_ga("29/30") == "29-30"
    assert norm_ga("6 I") == "6-1"
    assert norm_ga("GA06-1") == "6-1"
    assert norm_ga("73.1") == "73-1"


def test_parse_names():
    assert parse_names("Charles H. Seibert.") == ["Charles H. Seibert"]
    assert parse_names("Gregory Fried and Richard Polt , New Haven") == ["Gregory Fried", "Richard Polt"]
    assert parse_names("Joan Stambaugh, New York, Harper & Row, 1972.") == ["Joan Stambaugh"]
    assert parse_names("Pete Ferreira 1 I.") == ["Pete Ferreira"]


def test_parse_signature():
    s = parse_signature("Martin Heidegger ( GA 65 ) Beiträge zur Philosophie (Vom Ereignis)")
    assert s["kind"] == "heidegger" and s["ga"] == "65"
    s = parse_signature("Being and Time (M&R) by Martin Heidegger")
    assert s["kind"] == "heidegger" and s["title"] == "Being and Time (M&R)"
    s = parse_signature("Jussi Backman - Complicated Presence : Heidegger and the Postmetaphysical Unity of Being")
    assert s["kind"] == "research" and s["authors"] == ["Jussi Backman"]
    s = parse_signature("Francisco J. Gonzalez - Human Life in Motion : Heidegger's Unpublished Seminars "
                        "on Aristotle as Preserved by Helene Weiss")
    assert s["authors"] == ["Francisco J. Gonzalez"]


def test_evidence_verification():
    pt = PageText("beyng essentially occurs its own essence (event) [ das Seyn west\n allein ]")
    assert pt.verify("[ das Seyn west allein ]") == "exact"
    assert pt.verify("[das Seyn west allein]") == "normalized"
    assert pt.verify("[das Sein west allein]") is None


@pytest.mark.skipif(not (config.DET_DIR / "entities.json").exists(), reason="prvo pokreni deterministic")
def test_llm_validation_with_simulated_response(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LLM_CACHE_DIR", tmp_path)
    pages, _ = read_pages(config.DATA_PATH)
    url = "https://www.beyng.com/pages/en/ContributionsEvent/ContributionsEvent.372.html"
    jobs, _ = llm_extract.build_jobs([p for p in pages if p["url"] == url])
    assert jobs, "stranica mora biti kandidat"
    simulated = {"renderings": [
        {"source_form": "Seyn", "source_lang": "de", "target_form": "beyng", "target_lang": "en",
         "kind": "translation_in_text", "attributed_to": None,
         "evidence": "beyng alone essentially occurs its own essence (event) [ das Seyn west allein das Wesen seiner selbst (Ereignis) ]"},
        {"source_form": "Ereignis", "source_lang": "de", "target_form": "event", "target_lang": "en",
         "kind": "translation_in_text", "attributed_to": None,
         "evidence": "its own essence (event) [ das Seyn west allein das Wesen seiner selbst (Ereignis) ]"},
        # izmišljen dokaz -> mora biti odbačen
        {"source_form": "Ereignis", "source_lang": "de", "target_form": "enowning", "target_lang": "en",
         "kind": "translation_in_text", "attributed_to": None,
         "evidence": "Ereignis is translated as enowning"},
    ], "term_relations": [], "concepts_discussed": [
        {"form": "beyng", "lang": "en", "evidence": "the unusualness of beyng denied"}]}
    for j in jobs:
        (tmp_path / f"{j['job_id']}.json").write_text(
            json.dumps({"job_id": j["job_id"], "model": "simulated", "usage": {}, "result": simulated}),
            encoding="utf-8")
    det = KGStore.load(config.DET_DIR)
    st, rep = llm_extract.facts_from_cache(jobs, det)
    assert rep["renderings_accepted"] == 2
    assert rep["rejected:evidence_not_in_document"] == 1
    valid, rejected = st.validate()
    assert not rejected
    preds = {(f["subject"], f["predicate"], f["object"]) for f in valid if isinstance(f["object"], str)}
    assert ("term/de/Seyn", "ek:renderedAs", "term/en/beyng") in preds
    assert ("term/de/Ereignis", "ek:renderedAs", "term/en/enowning") not in preds
    assert ("concept/de/Seyn", "skosxl:prefLabel", "term/de/Seyn") in preds
    # translator iz determinističkog sloja (Rojcewicz & Vallega-Neu) – posebno označena izvedena veza
    assert any(f["predicate"] == "ek:byTranslator" for f in valid)


# ---------------------------------------------------------------------------
# Naknadna obrada (bez API-ja)
# ---------------------------------------------------------------------------
from ekg.deterministic import make_concept, make_term
from ekg.model import term_id
from ekg.postprocess import apply_term_corrections, de_key, normalize_concepts


def _store_with(forms):
    st = KGStore()
    st.entity("page/x", "WebPage", "x", "u")
    for form, lang in forms:
        ev = dict(url="u", evidence=f"... {form} ...", verification="exact")
        t = make_term(st, form, lang, "u", ev, "test")
        c = make_concept(st, form, lang, t, "u", ev, "test")
        if c:
            st.fact("page/x", "ek:discussesConcept", c, method="test", **ev)
    return st


def test_de_key():
    assert de_key("transzendentale Methode") == de_key("transzendentalen Methode")
    assert de_key("die ontologische Differenz") == de_key("der ontologischen Differenz")
    assert de_key("Sein") != de_key("sein") and de_key("Sein") != de_key("Seyn")


def test_normalize_concepts_conservative():
    st = _store_with([("transzendentale Methode", "de"), ("transzendentale Methode", "de"),
                      ("transzendentalen Methode", "de"), ("Seyn", "de"), ("Seyns", "de"),
                      ("Sein", "de"), ("sein", "de"), ("Ereignis", "de"), ("Wahrheit des Seyns", "de")])
    out, log = normalize_concepts(st)
    merged = {(m["variant"], m["canonical"]) for m in log}
    assert ("transzendentalen Methode", "transzendentale Methode") in merged
    assert ("Seyns", "Seyn") in merged
    assert len(log) == 2                      # Sein/sein/Seyn/Ereignis/"Wahrheit des Seyns" NE
    # (dodatni slučajevi iz pune ekstrakcije su u test_review_cases)
    assert "concept/de/transzendentalen_Methode" not in out.entities
    preds = {(f["subject"], f["predicate"], f["object"]) for f in out.facts.values()
             if isinstance(f["object"], str)}
    assert ("concept/de/Seyn", "skosxl:hiddenLabel", "term/de/Seyns") in preds
    assert ("page/x", "ek:discussesConcept", "concept/de/Seyn") in preds
    assert not out.validate()[1]


def test_term_correction_keeps_source_form():
    st = _store_with([("amking one's own", "en")])
    out, log = apply_term_corrections(st)
    old, new = term_id("amking one's own", "en"), term_id("making one's own", "en")
    assert log and new in out.entities
    lf = {f["subject"]: f["object"]["literal"] for f in out.facts.values() if f["predicate"] == "skosxl:literalForm"}
    assert lf[old] == "amking one's own"       # izvor sačuvan
    assert lf[new] == "making one's own"
    assert not out.validate()[1]


def test_review_cases_from_full_run():
    """Slučajevi pronađeni u concept_merges.json / duplicate_candidates.json posle pune ekstrakcije."""
    st = _store_with([("Nicht", "de"), ("Nichts", "de"), ("das Nichts", "de"),
                      ("Seiend", "de"), ("Seiendes", "de"), ("das Seiende", "de"),
                      ("Staunen", "de"), ("Staunens", "de"), ("Staunens", "de"),
                      ("»Sein«", "de"), ("Sein", "de"), ("sein", "de"),
                      ("Ereignis", "de"), ("Er-eignis", "de"), ("fordern", "de"), ("Fördern", "de"),
                      ("φύσις", "grc"), ("ϕύσις", "grc"), ("Φύσις", "grc"),
                      ("ἀληθές", "grc"), ("ἀληθὲς", "grc"), ("ἐν", "grc"), ("ἕν", "grc"),
                      ("τὰ φυσικά", "grc"), ("Τὰ φυσικά", "grc"), ("Ratio", "la"), ("ratio", "la")])
    out, log = normalize_concepts(st)
    merged = {(m["variant"], m["canonical"]) for m in log}
    pairs = {frozenset(p) for p in merged}
    assert ("das Nichts", "Nichts") in merged
    assert frozenset({"Nicht", "Nichts"}) not in pairs           # Nicht ≠ Nichts
    assert frozenset({"Seiendes", "das Seiende"}) in pairs     # isti pojam (das Seiende / Seiendes)
    assert not any("Seiend" == v or "Seiend" == c for v, c in merged)   # 'Seiend' ostaje zaseban
    assert ("Staunens", "Staunen") in merged                    # kanonski je osnovni oblik
    assert ("»Sein«", "Sein") in merged
    for a, b in [("Sein", "sein"), ("Ereignis", "Er-eignis"), ("fordern", "Fördern"), ("ἐν", "ἕν")]:
        assert frozenset({a, b}) not in pairs
    assert ("ϕύσις", "φύσις") in merged and ("Φύσις", "φύσις") in merged
    assert ("ἀληθὲς", "ἀληθές") in merged
    assert ("Τὰ φυσικά", "τὰ φυσικά") in merged
    assert ("Ratio", "ratio") in merged
    assert not out.validate()[1]


@pytest.mark.skipif(not (config.OUT_DIR / "rdf" / "ereignis_kg.ttl").exists(), reason="prvo pokreni build_rdf.py")
def test_viz_data_has_nodes_edges_and_evidence():
    from ekg.viz_data import build_viz_data
    d = build_viz_data()
    assert d["meta"]["nodes"] == len(d["nodes"]) > 0
    types = d["types"]
    by_uri = {n[0]: n for n in d["nodes"]}
    # stranice su predstavljene originalnim URL-om
    assert any(u.startswith("https://www.beyng.com/pages/") and types[n[1]] == "WebPage" for u, n in by_uri.items())
    # bar jedna veza nosi doslovni citat (npr. leksikonska odrednica)
    assert any(e[3] and e[3][0][1] for e in d["edges"])
    # izvedene veze su označene i nemaju citat
    assert all(e[3] == [] for e in d["edges"] if e[5] == 1)


def test_ids_are_injective():
    """Dva različita oblika nikad ne smeju dobiti isti ID (inače Term dobija dva skosxl:literalForm)."""
    from ekg.model import concept_id
    forms = ["one's own", "ones own", "Sein?", "Sein", "Da/sein", "Da sein", "Da_sein", "[Seyn]", "Seyn"]
    assert len({term_id(f, "de") for f in forms}) == len(forms)
    assert len({concept_id(f, "de") for f in forms}) == len(forms)
    assert term_id("Ereignis", "de") == "term/de/Ereignis"          # uobičajeni oblici ostaju čitljivi
