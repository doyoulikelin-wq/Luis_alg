"""Map the public routing catalogue to reviewable PDF editions without exporting text."""
import argparse
import json
from pathlib import Path
import uuid

from classics_search import SOURCE_KINDS, verified_excerpt
from material_works import catalogue
from materials import ARCHIVE_NAMESPACE
from prepare_material_corpus import BOOKS


HERE = Path(__file__).resolve().parent
ROUTES = HERE.parent / "llm" / "classics.json"
OUTPUT = HERE / "classic_links.json"


def reviewed_pdfs():
    works, _ = catalogue()
    holdings = {item["path"]: (work, edition, item) for work in works.values()
                for edition in work["editions"] for item in edition["items"]}
    result = {}
    for path, digest, _ in BOOKS:
        if not path.endswith(".pdf"):
            continue
        work, edition, item = holdings[path]
        mid = str(uuid.uuid5(ARCHIVE_NAMESPACE, path))
        result[digest] = mid, dict(work_id=work["id"], title=work["title"],
                                   edition=edition["title"], label=item["label"],
                                   relative_path=path, pdf_sha256=digest)
    return result


def build(seed):
    routes = json.loads(ROUTES.read_text(encoding="utf-8"))
    sources = {s["source_id"]: s for s in seed["sources"]}
    methods = {r["passage_id"] for r in seed["rule_passages"] if r["support_kind"] == "method_basis"}
    pdfs = reviewed_pdfs()
    materials = {}
    entries = []
    chapters = []
    for p in seed["passages"]:
        pid = p["passage_id"]
        src = sources[p["source_id"]]
        if pid not in methods or src["source_kind"] not in SOURCE_KINDS:
            continue
        if p["source_kind"] != src["source_kind"] or not verified_excerpt(dict(p, title=src["title"])):
            raise ValueError(f"Invalid classical evidence: {pid}")
        chapter = dict(id=pid, book=src["title"], chapter=p["section"])
        chapters.append(dict(chapter, scope=p["support_scope"]))
        pages = p["pdf_pages"]
        if not pages or any(type(n) is not int or n < 1 for n in pages):
            raise ValueError(f"Invalid PDF pages: {pid}")
        if src["media_type"] == "application/pdf":
            basis = "content_sha256"
        elif src["media_type"] == "image/png" and pages == [src["source_pdf_page"]]:
            basis = "book_pdf_sha256"
        else:
            raise ValueError(f"Unsupported source or inconsistent page image: {pid}")
        if src.get(basis) not in pdfs:
            raise ValueError(f"No reviewed PDF for {pid} using {basis}")
        mid, material = pdfs[src[basis]]
        materials[mid] = material
        entries.append(dict(chapter, material_id=mid, source_id=src["source_id"],
                            link_basis=basis, source_sha256=src["content_sha256"],
                            pdf_pages=pages, printed_pages=p["printed_pages"],
                            quote_sha256=p["quote_sha256"]))
    if chapters != routes["entries"]:
        raise ValueError("Method passages differ from llm/classics.json")
    return dict(catalog_revision=routes["revision"], materials=materials, entries=entries)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=Path, required=True, help="Private GX evidence_seed.json")
    parser.add_argument("--check", action="store_true", help="Compare without writing the index")
    args = parser.parse_args()
    links = build(json.loads(args.seed.read_text(encoding="utf-8")))
    data = json.dumps(links, ensure_ascii=False, indent=2) + "\n"
    if args.check:
        if OUTPUT.read_text(encoding="utf-8") != data:
            raise SystemExit("classic_links.json differs from the current catalogues and GX evidence")
    else:
        OUTPUT.write_text(data, encoding="utf-8")
    print(f'{len(links["entries"])} indexed passages, {len(links["materials"])} reviewed PDFs.')


if __name__ == "__main__":
    main()
