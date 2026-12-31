"""Release layouts use the expected save path without writing any real progress."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from main import persistent_data_root


class V4ReleasePaths(unittest.TestCase):
    def test_v44_and_rollbacks_share_in_place_data(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            root.mkdir()
            for name in ("main.py", "build.cmd"):
                (root / name).touch()
            for target in (
                "dist_v3", "dist_v4", "dist_v4_1", "dist_v4_2",
                "dist_v4_2_1", "dist_v4_2_2", "dist_v4_3", "dist_v4_4",
            ):
                with self.subTest(target=target):
                    exe_dir = root / target / "Sundot"
                    exe_dir.mkdir(parents=True)
                    self.assertEqual(
                        persistent_data_root(exe_dir, True), root / "data_v2"
                    )
            self.assertEqual(persistent_data_root(root, False), root / "data_v2")
            self.assertFalse((root / "data_v2").exists())

    def test_copies_are_portable_even_inside_a_dist_v4_4_folder(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for relative in (Path("Sundot"), Path("dist_v4_4") / "Sundot"):
                with self.subTest(relative=relative):
                    exe_dir = root / relative
                    exe_dir.mkdir(parents=True)
                    self.assertEqual(
                        persistent_data_root(exe_dir, True), exe_dir / "data"
                    )


if __name__ == "__main__":
    unittest.main()
