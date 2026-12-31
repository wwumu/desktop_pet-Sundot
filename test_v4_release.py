"""Verify portable V4 and rollback use separate, correct paths."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from main import persistent_data_root

class V4ReleasePaths(unittest.TestCase):
    def test_v4_and_v3_share_existing_data_and_copies_are_portable(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)/"project"
            root.mkdir()
            for name in ("main.py","build.cmd"):
                (root/name).touch()
            for target in ("dist_v3","dist_v4","dist_v4_1","dist_v4_2","dist_v4_2_1","dist_v4_2_2","dist_v4_3"):
                exe=root/target/"Sundot"
                exe.mkdir(parents=True)
                self.assertEqual(persistent_data_root(exe, True), root/"data_v2")
            self.assertEqual(persistent_data_root(root, False), root/"data_v2")
            copied=Path(tmp)/"Sundot"
            copied.mkdir()
            self.assertEqual(persistent_data_root(copied, True), copied/"data")
if __name__=="__main__":
    unittest.main()
