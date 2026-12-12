"""Exercise the published manifests and both indices without the private library."""
from collections import Counter
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import classics_search as classics
import material_works
from prepare_material_corpus import BOOKS


class WorkIndexTest(unittest.TestCase):
    def test_every_holding_maps_to_one_work(self):
        indexed, paths = material_works.catalogue()
        projections = json.loads(Path(__file__).with_name("material_excerpt_index.json").read_text())
        originals = {p for p, _sha, _title in BOOKS}
        derived = {"档案原文/" + r["filename"] for r in projections}
        members = [i["path"] for w in indexed.values() for e in w["editions"] for i in e["items"]]
        self.assertCountEqual(members, originals | derived)
        self.assertEqual(set(json.loads(paths)), originals | derived)
        self.assertEqual((len(originals), len(derived)), (16, 62))
        self.assertEqual(Counter(w["kind"] for w in indexed.values()), {"book":12, "article":32, "other":5})
        self.assertEqual(sum(len(r["pieces"]) for r in projections), 2677)


class CitationIndexTest(unittest.TestCase):
    def test_build_ranking_confirm_quote_and_reject_changed_digest(self):
        text = "月令是这段合成测试文字的检索主题。此句仅用于验证程序。"
        row = dict(passage_id="test-passage", source_id="test-source", section="月令",
                   quote=text, quote_sha256=classics.digest(text), source_kind="classical_commentary",
                   verification_status="archived_source_and_excerpt_hash_verified")
        seed = dict(sources=[dict(source_id="test-source", title="检索测试册", source_kind="classical_commentary")],
                    passages=[row], rule_passages=[dict(passage_id="test-passage", support_kind="method_basis")])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "seed.json"
            cells = root / "cells.json"
            db = root / "search.sqlite3"
            source.write_text(json.dumps(seed))
            cells.write_text('{"cells":{}}')
            with patch.dict(os.environ, GUIGUI_CLASSICS_DB=str(db)):
                counts = classics.build_database(source, cells, db)
                self.assertEqual(counts, {"检索测试册":1})
                found = classics.retrieve("月令是什么意思？")
                self.assertIn("test-passage", found)
                self.assertEqual(found["test-passage"]["chapter"], "月令")
                exact = classics.exact_matches("这段合成测试文字", "月令")
                self.assertEqual(exact["test-passage"]["quote"], "这段合成测试文字")
                self.assertFalse(classics.exact_matches("查无此句", "月令"))
                row["quote"] += "修改"
                source.write_text(json.dumps(seed))
                with self.assertRaisesRegex(ValueError, "Invalid classical evidence"):
                    classics.build_database(source, cells, db)
                self.assertTrue(classics.exact_matches("这段合成测试文字", "月令"))


if __name__ == "__main__":
    unittest.main()
