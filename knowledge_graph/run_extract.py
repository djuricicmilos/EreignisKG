"""Komandna linija za ekstrakciju entiteta i veza.

Primeri (PowerShell, iz korena projekta EKG-Exp1):
    python run_extract.py deterministic
    python run_extract.py llm-estimate
    python run_extract.py llm-sync --limit 20
    python run_extract.py llm-batch-submit
    python run_extract.py llm-batch-collect
    python run_extract.py merge
"""
import argparse
import json
import sys
import time
from collections import Counter
from datetime import datetime, timezone

from ekg import config
from ekg.model import KGStore, read_pages

# Windows konzola podrazumevano nije UTF-8 -> grčka slova bi izazvala grešku pri ispisu
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def cmd_deterministic(args):
    from ekg.deterministic import DeterministicExtractor
    t0 = time.time()
    pages, parse_errors = read_pages(config.DATA_PATH)
    ex = DeterministicExtractor(pages)
    st = ex.run()
    link_report = None
    if args.links:
        from ekg.link_extract import RawLinks, extract_links
        with RawLinks(config.LINK_MANIFEST, config.LINK_RAW_ZIP, config.LINK_CRAWL_DB) as raw:
            if {p["url"] for p in pages} != set(raw.manifest):
                raise ValueError("Manifest and pages.jsonl URL sets differ")
            link_report = extract_links(st, raw, config.DET_DIR / "link_audit.jsonl")
        if link_report["errors"]:
            raise RuntimeError(f"RAW link extraction failed: {link_report['errors'][:5]}")
        print(json.dumps(link_report, ensure_ascii=False, indent=1))
    extra = {
        "run": {"started": datetime.now(timezone.utc).isoformat(), "seconds": round(time.time() - t0, 1),
                "extractor_version": config.EXTRACTOR_VERSION, "input": str(config.DATA_PATH)},
        "documents": {
            "lines_read": len(pages) + len(parse_errors),
            "json_parse_errors": len(parse_errors),
            "processed": ex.stats["processed"],
            "skipped": sum(v for k, v in ex.stats.items() if k.startswith("skipped:")),
            "skipped_by_reason": {k.split(":", 1)[1]: v for k, v in ex.stats.items() if k.startswith("skipped:")},
            "failed": ex.stats["failed"],
            "by_page_type_processed": dict(Counter(
                p.get("page_type") for p in pages if not ex.skip_reason(p))),
        },
        "collections": len(ex.collections),
        "collections_by_type": dict(Counter(c["type"] for c in ex.collections.values())),
        "correspondsTo_resolved": ex.stats["correspondsTo_resolved"],
        "title_match_links": ex.stats["title_match_links"],
        "translationOf_from_footers": ex.stats["translationOf_from_footers"],
        "manual_review_candidates": len(ex.review),
    }
    if link_report is not None:
        extra["links"] = link_report
    report = st.dump(config.DET_DIR, extra)
    config.DET_DIR.mkdir(parents=True, exist_ok=True)
    for name, data in [("skipped.json", ex.skipped), ("failed.json", ex.failed + parse_errors),
                       ("review.json", ex.review),
                       ("collections.json", [{k: v for k, v in c.items() if k != "example"}
                                             for c in ex.collections.values()])]:
        with open(config.DET_DIR / name, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
    print(json.dumps({k: report[k] for k in ("documents", "entities_total", "entities_by_type", "facts_valid",
                                              "facts_rejected", "rejected_by_reason")},
                     ensure_ascii=False, indent=1))
    print(f"\nIzlaz: {config.DET_DIR}")


def cmd_llm_estimate(args):
    from ekg.llm_extract import build_jobs, estimate
    pages, _ = read_pages(config.DATA_PATH)
    from ekg.llm_extract import cache_path
    jobs, sel = build_jobs(pages, scope=args.scope)
    todo = [j for j in jobs if not cache_path(j["job_id"]).exists()]
    print(json.dumps({"selection": sel, "model": config.LLM_MODEL,
                      "already_cached_jobs": len(jobs) - len(todo), "jobs_to_send": len(todo),
                      "estimate_for_jobs_to_send": estimate(todo)}, ensure_ascii=False, indent=1))


def cmd_llm_sync(args):
    from ekg.llm_extract import build_jobs, run_sync
    pages, _ = read_pages(config.DATA_PATH)
    jobs, sel = build_jobs(pages, scope=args.scope)
    if args.limit:
        jobs = jobs[: args.limit]
    print(f"Poslova (chunk-ova): {len(jobs)} | model: {config.LLM_MODEL}")
    print(json.dumps(run_sync(jobs, workers=args.workers), indent=1))


def cmd_llm_batch_submit(args):
    from ekg.llm_extract import build_jobs, batch_submit
    pages, _ = read_pages(config.DATA_PATH)
    jobs, _ = build_jobs(pages, scope=args.scope)
    if args.limit:
        jobs = jobs[: args.limit]
    print(json.dumps(batch_submit(jobs, chunk_size=args.batch_size), indent=1))


def cmd_llm_batch_collect(args):
    from ekg.llm_extract import batch_collect
    print(json.dumps(batch_collect(wait=args.wait), indent=1))


def cmd_merge(args):
    from ekg.llm_extract import build_jobs, facts_from_cache
    pages, _ = read_pages(config.DATA_PATH)
    det = KGStore.load(config.DET_DIR)
    jobs, _ = build_jobs(pages, scope=args.scope)
    llm_store, llm_report = facts_from_cache(jobs, det)
    llm_store.dump(config.LLM_DIR, {"llm": llm_report})
    merged = KGStore()
    merged.merge(det)
    merged.merge(llm_store)
    with open(config.DET_DIR / "report.json", encoding="utf-8") as fh:
        det_report = json.load(fh)
    from ekg.postprocess import apply_term_corrections, normalize_concepts
    merged, corr_log = apply_term_corrections(merged)
    merged, merge_log = normalize_concepts(merged)
    config.KG_DIR.mkdir(parents=True, exist_ok=True)
    with open(config.KG_DIR / "concept_merges.json", "w", encoding="utf-8") as fh:
        json.dump(corr_log + merge_log, fh, ensure_ascii=False, indent=1)
    dups = merged.duplicate_candidates()
    report = merged.dump(config.KG_DIR, {"documents": det_report["documents"], "llm": llm_report,
                                         "duplicate_candidates": len(dups),
                                         "links": det_report.get("links"),
                                         "term_corrections_applied": len(corr_log),
                                         "concept_merges": len(merge_log)})
    with open(config.KG_DIR / "duplicate_candidates.json", "w", encoding="utf-8") as fh:
        json.dump(dups, fh, ensure_ascii=False, indent=1)
    print(json.dumps({k: report[k] for k in ("entities_total", "facts_valid", "facts_rejected",
                                              "rejected_by_reason", "llm")}, ensure_ascii=False, indent=1))
    print(f"\nIzlaz: {config.KG_DIR}")


def cmd_verify(args):
    """Nezavisna provera: svaki dokaz u izlazu se ponovo traži u izvornom zapisu iz pages.jsonl."""
    from ekg.textnorm import PageText, norm
    target = {"det": config.DET_DIR, "kg": config.KG_DIR}[args.which]
    pages = {p["url"]: p for p in read_pages(config.DATA_PATH)[0]}
    texts = {}
    ok, bad = Counter(), []
    with open(target / "facts.json", encoding="utf-8") as fh:
        facts = json.load(fh)
    raw = None
    if any(ev["verification"] == "html:link" for f in facts for ev in f["evidence"]):
        from ekg.link_extract import RawLinks
        raw = RawLinks(config.LINK_MANIFEST, config.LINK_RAW_ZIP, config.LINK_CRAWL_DB)
    for f in facts:
        for ev in f["evidence"]:
            rec = pages.get(ev["url"])
            kind = ev["verification"]
            if kind == "html:link":
                good = rec is not None and raw.verify(ev["url"], ev["text"])
            elif rec is None:
                good = kind == "url" and ev["url"].startswith("https://www.beyng.com/pages/")  # URL kolekcije
            elif kind == "url":
                good = norm(ev["text"]) in rec["url"] or ev["text"] == rec["url"]
            elif kind == "metadata:title":
                good = norm(ev["text"]) == norm(rec.get("title") or "")
            elif kind == "metadata:headings":
                heads = {norm(h) for h in rec.get("headings") or []}
                good = all(norm(part) in heads for part in ev["text"].split(" | "))
            else:
                if ev["url"] not in texts:
                    texts[ev["url"]] = PageText(rec.get("text") or "")
                pt = texts[ev["url"]]
                good = pt.verify(ev["text"]) is not None
            ok[(kind, good)] += 1
            if not good:
                bad.append({"fact": f["id"], **ev})
    if raw is not None:
        raw.close()
    summary = {f"{k}:{'OK' if g else 'NIJE PRONAĐEN'}": v for (k, g), v in sorted(ok.items())}
    print(json.dumps({"evidence_checked": sum(ok.values()), "by_kind": summary, "not_found": len(bad)},
                     ensure_ascii=False, indent=1))
    with open(target / "verify_not_found.json", "w", encoding="utf-8") as fh:
        json.dump(bad, fh, ensure_ascii=False, indent=1)


def main():
    ap = argparse.ArgumentParser(description="Ereignis KG – ekstrakcija entiteta i veza")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("deterministic")
    p.add_argument("--links", action="store_true", help="Dodaj veze iz originalnog HTML-a i crawl.db")
    p.set_defaults(fn=cmd_deterministic)
    for name, fn in [("llm-estimate", cmd_llm_estimate), ("llm-sync", cmd_llm_sync),
                     ("llm-batch-submit", cmd_llm_batch_submit), ("merge", cmd_merge)]:
        p = sub.add_parser(name)
        p.add_argument("--scope", choices=["candidates", "all"], default="candidates",
                       help="candidates = samo stranice sa višejezičnim/terminološkim signalima")
        p.add_argument("--limit", type=int, default=0)
        p.add_argument("--workers", type=int, default=4)
        p.add_argument("--batch-size", type=int, default=2000)
        p.set_defaults(fn=fn)
    p = sub.add_parser("verify")
    p.add_argument("which", choices=["det", "kg"], nargs="?", default="kg")
    p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("llm-batch-collect")
    p.add_argument("--wait", action="store_true", help="čekaj dok se batch ne završi")
    p.set_defaults(fn=cmd_llm_batch_collect)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
