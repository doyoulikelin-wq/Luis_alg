"""Check public route-to-edition joins without the private evidence seed."""
from collections import Counter
import json
import unittest

import build_classic_links as links
import build_index
from classics_search import digest


class ClassicLinksTest(unittest.TestCase):
    def test_review_directory_is_current(self):
        self.assertEqual(build_index.OUTPUT.read_text(encoding="utf-8"), build_index.render(),
                         "Rebuild the directory with python3 -B materials/build_index.py")

    def test_all_routes_have_an_unambiguous_review_file(self):
        routes = json.loads(links.ROUTES.read_text(encoding="utf-8"))
        index = json.loads(links.OUTPUT.read_text(encoding="utf-8"))
        entries, files = index["entries"], index["materials"]
        self.assertEqual(index["catalog_revision"], routes["revision"])
        self.assertEqual([(r["id"], r["book"], r["chapter"]) for r in entries],
                         [(r["id"], r["book"], r["chapter"]) for r in routes["entries"]])
        self.assertEqual(len({r["id"] for r in entries}), 42)
        self.assertEqual(set(files), {r["material_id"] for r in entries})
        pdfs = links.reviewed_pdfs()
        for mid, file in files.items():
            self.assertEqual(pdfs[file["pdf_sha256"]], (mid, file))
        counts = Counter()
        for row in entries:
            file = files[row["material_id"]]
            counts[file["pdf_sha256"][:8], row["link_basis"]] += 1
            self.assertEqual(row["link_basis"] == "content_sha256",
                             row["source_sha256"] == file["pdf_sha256"])
            self.assertTrue(row["pdf_pages"] and all(n > 0 for n in row["pdf_pages"]))
            self.assertRegex(row["quote_sha256"], r"^[0-9a-f]{64}$")
            self.assertNotIn("quote", row)
        self.assertEqual(counts, {
            # The two volumes of 三命通会 must remain distinguishable even with the same title.
            ("71402a78", "content_sha256"): 21, ("71402a78", "book_pdf_sha256"): 2,
            ("c6eac6fc", "content_sha256"): 1, ("b90f9e72", "book_pdf_sha256"): 6,
            ("d6a7d1da", "content_sha256"): 2, ("d6a7d1da", "book_pdf_sha256"): 10,
        })

    def test_same_title_cannot_replace_missing_parent_or_wrong_page(self):
        source = dict(source_id="img", source_kind="classical_primary_body", title="子平真诠",
                      media_type="image/png", content_sha256=digest("image"), source_pdf_page=93)
        passage = dict(passage_id="example", section="论杂格", source_id="img", pdf_pages=[93],
                       source_kind=source["source_kind"], support_scope="测试", quote="合成测试文本",
                       quote_sha256=digest("合成测试文本"),
                       verification_status="exact_pinned_page_image_excerpt_visually_verified")
        seed = dict(sources=[source], passages=[passage],
                    rule_passages=[dict(passage_id="example", support_kind="method_basis")])
        with self.assertRaisesRegex(ValueError, "No reviewed PDF"):
            links.build(seed)
        source["source_pdf_page"] = 94
        with self.assertRaisesRegex(ValueError, "inconsistent page image"):
            links.build(seed)
