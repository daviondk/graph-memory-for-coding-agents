"""Small constructed checks of the historical write extraction; requires Polars to import prepare."""
import json
import unittest
from collections import Counter
from prepare import patch_record, trace


class HistoricalEditExtraction(unittest.TestCase):
    def test_return_to_original_and_error_receipts(self):
        rows = []
        def edit(call, old, new, filename="/testbed/widget.py", outcomes=(False,)):
            rows.append({"type":"assistant","message":{"content":[{"type":"tool_use","id":call,"name":"Edit",
                        "input":{"file_path":filename,"old_string":old,"new_string":new}}]}})
            for error in outcomes:
                rows.append({"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":call,"is_error":error}]}})
        edit("first","old_label shared", "new_label shared")
        edit("second","new_label shared", "old_label shared")
        edit("third","", "new_label", "/testbed/other.py")
        edit("bad","", "erroneous_term", outcomes=(True,))
        edit("duplicate","", "ambiguous_term", outcomes=(False,False))
        edit("outside","", "outside_term", "/tmp/file.py")
        counts = Counter()
        out = trace("\n".join(map(json.dumps,rows)).encode(), "abc", counts)
        self.assertEqual(out["unsigned"], {"new_label","old_label"})
        self.assertEqual(out["positive"], {"new_label"})
        self.assertFalse(out["negative"])
        self.assertEqual((counts["confirmed_edits"],counts["unconfirmed"],counts["outside"]), (3,2,1))

    def test_patch_hunk_and_file_boundaries(self):
        # Replacing a name and undoing it in another hunk cancels only within that file.
        patch = "\n".join(["diff --git a/a.py b/a.py","--- a/a.py","+++ b/a.py","@@ -1 +1 @@","-first","second_context","+second",
                           "@@ -7 +7 @@","-second","+first","diff --git a/b.py b/b.py","@@ -1 +1 @@","-second","+third"])
        record = patch_record(patch,"abc")
        self.assertEqual(record["positive"], {"third"})
        self.assertEqual(record["negative"], {"second"})
        self.assertEqual(record["unsigned"], {"first","second","third"})


if __name__ == "__main__":
    unittest.main()
