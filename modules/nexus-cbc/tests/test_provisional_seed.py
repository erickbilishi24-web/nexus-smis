import json
import os
import sqlite3
import tempfile
import time
import threading
import unittest

from nexus_cbc import db, provisional


class ProvisionalSeedTest(unittest.TestCase):
    def test_seed_is_idempotent_and_does_not_replace_active_design(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = os.path.join(tmp, "package.json")
            payload = {
                "format": "nexus-ai-provisional-v1",
                "records": [{
                    "file_name": "AI provisional Grade 12 Biology.json",
                    "sha256": "seed-biology-v1",
                    "grade": "Grade 12",
                    "learning_area": "Biology",
                    "strands": [{"number": "1", "name": "Living Systems", "sub_strands": [{
                        "code": "AI.1.1", "name": "Cells", "allocated_lessons": 2,
                        "resources": ["Microscope"],
                        "slos": [{"letter": "a", "text": "Identify cells", "kind": "knowledge"}],
                        "experiences": [{"idx": 1, "text": "Observe a prepared slide"}],
                        "kiqs": [{"idx": 1, "text": "What makes a cell a living system?"}],
                        "units": [{"seq": 1, "title": "Cell structures", "detail": {"focus": "cells"}}],
                    }]}],
                }],
            }
            with open(package, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            con = db.connect(os.path.join(tmp, "cbc.sqlite"))
            first = provisional.seed(con, package)
            second = provisional.seed(con, package)
            self.assertEqual(first, {"imported": 1, "skipped": 0, "units": 2})
            self.assertEqual(second, {"imported": 0, "skipped": 1, "units": 0})
            doc = con.execute("select * from curriculum_document where grade='12' and learning_area='Biology'").fetchone()
            self.assertEqual((doc["train_status"], doc["needs_review"], doc["is_active"]), ("AI_PROVISIONAL", 1, 1))
            self.assertEqual(con.execute("select count(*) from teachable_unit").fetchone()[0], 2)
            unit = con.execute("select status,generator from teachable_unit order by seq").fetchone()
            self.assertEqual(tuple(unit), ("DRAFT_REVIEW_REQUIRED", "AI-provisional"))
            con.close()

    def test_concurrent_worker_startup_is_serialized(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = os.path.join(tmp, "package.json")
            payload = {
                "format": "nexus-ai-provisional-v1",
                "records": [{"sha256": "concurrent-v1", "grade": "Grade 11", "learning_area": "Biology", "strands": []}],
            }
            with open(package, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            db_path = os.path.join(tmp, "cbc.sqlite")
            results, errors = [], []

            def worker():
                con = None
                try:
                    for _ in range(20):
                        try:
                            con = db.connect(db_path)
                            break
                        except sqlite3.OperationalError as exc:
                            if "locked" not in str(exc).lower():
                                raise
                            time.sleep(0.05)
                    if con is None:
                        raise RuntimeError("SQLite remained locked during startup")
                    results.append(provisional.seed(con, package))
                except BaseException as exc:  # surface worker failures in the test thread
                    errors.append(exc)
                finally:
                    if con is not None:
                        con.close()

            threads = [threading.Thread(target=worker) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(errors, [])
            self.assertEqual(sum(result["imported"] for result in results), 1)
            self.assertEqual(sum(result["skipped"] for result in results), 1)

    def test_grade_and_area_aliases_match_selector_catalogue(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = os.path.join(tmp, "package.json")
            payload = {
                "format": "nexus-ai-provisional-v1",
                "records": [{"sha256": "grade11-ict", "grade": "Grade 11", "learning_area": "ICT Skills", "strands": []}],
            }
            with open(package, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            con = db.connect(os.path.join(tmp, "cbc.sqlite"))
            provisional.seed(con, package)
            row = con.execute("select grade,learning_area from curriculum_document where sha256='grade11-ict'").fetchone()
            self.assertEqual(tuple(row), ("11", "Information and Communication Technology"))
            con.close()

    def test_structured_design_gets_units_from_curriculum_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = os.path.join(tmp, "package.json")
            with open(package, "w", encoding="utf-8") as fh:
                json.dump({"format": "nexus-ai-provisional-v1", "records": []}, fh)
            con = db.connect(os.path.join(tmp, "cbc.sqlite"))
            doc = con.execute("""insert into curriculum_document
                (file_name,sha256,grade,learning_area,curriculum_version,status,ingested_at,family_key,version_no,is_active,train_status)
                values(?,?,?,?,?,?,?,?,?,?,?)""", ("official.pdf", "structured-v1", "11", "Biology", "2024", "extracted", db.now(), "11|biology", 1, 1, "extracted")).lastrowid
            strand = con.execute("insert into strand(doc_id,number,name) values(?,?,?)", (doc, "1", "Living systems")).lastrowid
            sub = con.execute("""insert into sub_strand
                (doc_id,strand_id,code,name,suggested_lessons,resources) values(?,?,?,?,?,?)""", (doc, strand, "1.1", "Cells", 2, '["Microscope"]')).lastrowid
            con.execute("insert into slo(sub_strand_id,letter,text) values(?,?,?)", (sub, "a", "Identify cell structures"))
            con.execute("insert into experience(sub_strand_id,idx,text) values(?,?,?)", (sub, 1, "Observe a prepared slide"))
            con.execute("insert into kiq(sub_strand_id,idx,text) values(?,?,?)", (sub, 1, "What makes a cell living?"))
            con.commit()
            provisional.seed(con, package)
            units = con.execute("select title,detail,status,generator from teachable_unit where sub_strand_id=? order by seq", (sub,)).fetchall()
            self.assertEqual(len(units), 2)
            detail = json.loads(units[0][1])
            self.assertEqual((units[0][2], units[0][3]), ("DRAFT_REVIEW_REQUIRED", "AI-provisional"))
            self.assertEqual(set(detail["outcomes"]), {"knowledge", "skill", "attitude"})
            self.assertEqual(detail["specific_learning_outcomes"], ["Identify cell structures"])
            self.assertIn("Cells", units[0][0])
            con.close()

    def test_legacy_official_names_are_normalized_for_selector(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = os.path.join(tmp, "package.json")
            with open(package, "w", encoding="utf-8") as fh:
                json.dump({"format": "nexus-ai-provisional-v1", "records": []}, fh)
            con = db.connect(os.path.join(tmp, "cbc.sqlite"))
            con.execute("""insert into curriculum_document
                (file_name,sha256,grade,learning_area,curriculum_version,status,ingested_at,family_key,version_no,is_active,train_status)
                values(?,?,?,?,?,?,?,?,?,?,?)""", ("official.pdf", "official-legacy", "Grade 11", "ICT Skills", "2024", "extracted", db.now(), "Grade 11|ict skills", 1, 1, "extracted"))
            con.commit()
            provisional.seed(con, package)
            row = con.execute("select grade,learning_area,is_active from curriculum_document where sha256='official-legacy'").fetchone()
            self.assertEqual(tuple(row), ("11", "Information and Communication Technology", 1))
            con.close()

    def test_existing_active_design_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = os.path.join(tmp, "package.json")
            payload = {"format": "nexus-ai-provisional-v1", "records": [{"sha256": "new", "grade": "7", "learning_area": "Mathematics", "strands": []}]}
            with open(package, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            con = db.connect(os.path.join(tmp, "cbc.sqlite"))
            con.execute("insert into curriculum_document(file_name,sha256,grade,learning_area,curriculum_version,status,ingested_at,family_key,version_no,is_active,train_status) values(?,?,?,?,?,?,?,?,?,?,?)", ("official.pdf", "official", "7", "Mathematics", "2024", "extracted", db.now(), "7|mathematics", 1, 1, "extracted"))
            con.commit()
            result = provisional.seed(con, package)
            self.assertEqual(result["imported"], 0)
            self.assertEqual(con.execute("select count(*) from curriculum_document").fetchone()[0], 1)
            con.close()


if __name__ == "__main__":
    unittest.main()
