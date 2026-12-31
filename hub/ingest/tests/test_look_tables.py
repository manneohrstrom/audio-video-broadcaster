"""Colour tables as filters (grade.py "table", look_render's "table:<id>").

Read, sampled with trilinear interpolation, blended by strength, missing ones refused. A made-up
table: the real ones (mac/make_look_table.swift, from Apple's filters) never go in the repo.
"""
import os
import shutil
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(REPO, "hub/ingest"))
import grade  # noqa: E402
import look_render  # noqa: E402


def made_up(r, g, b):
    """A curved, channel-mixing colour change (so interpolation and the order of channels show)."""
    return (min(1.0, 0.1 + 0.8 * r * r + 0.1 * b), g ** 0.5, 0.3 * r + 0.5 * b)


def write_table(path, size=5, title="Made up"):
    lines = ['TITLE "%s"' % title, "# a test table", "LUT_3D_SIZE %d" % size]
    for bi in range(size):
        for gi in range(size):
            for ri in range(size):
                lines.append("%.6f %.6f %.6f" % made_up(ri / (size - 1), gi / (size - 1), bi / (size - 1)))
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


class LookTableTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        write_table(os.path.join(self.folder, "madeup.cube"))
        self.addCleanup(setattr, grade, "TABLES_DIR", grade.TABLES_DIR)
        grade.TABLES_DIR = self.folder

    def test_grid_points_are_the_table(self):
        for colour in ([0, 0, 0], [1, 1, 1], [0.25, 0.75, 0.5], [1, 0, 0.25]):
            got = grade.grade_colour(colour, {"table": "madeup"})
            for value, expected in zip(got, made_up(*colour)):
                self.assertAlmostEqual(value, expected, places=5)

    def test_between_grid_points_is_trilinear(self):
        a, b = made_up(0.25, 0.5, 0.5), made_up(0.5, 0.5, 0.5)
        got = grade.grade_colour([0.375, 0.5, 0.5], {"table": "madeup"})
        for value, x, y in zip(got, a, b):
            self.assertAlmostEqual(value, (x + y) / 2, places=5)

    def test_strength_blends_with_the_original(self):
        colour = [0.25, 0.5, 0.75]
        full = grade.grade_with_strength(colour, {"table": "madeup"}, 1.0)
        half = grade.grade_with_strength(colour, {"table": "madeup"}, 0.5)
        for h, c, f in zip(half, colour, full):
            self.assertAlmostEqual(h, (c + f) / 2, places=6)

    def test_a_looks_table_filter_goes_into_the_renders_colour_table(self):
        look = {"filter": "table:madeup", "filter_strength": 1, "adjust": {}, "effects": {}}
        self.assertEqual(look_render.look_settings(look, {"filters": [], "adjustments": []})[1], {"table": "madeup"})
        path = os.path.join(self.folder, "look.cube")
        self.assertEqual(look_render.write_look_lut(path, look, {"filters": [], "adjustments": []}), path)
        size, rows = grade.read_cube(path)
        self.assertEqual(size, grade.LUT_SIZE)
        for value, expected in zip(rows[-1], made_up(1, 1, 1)):
            self.assertAlmostEqual(value, expected, places=5)

    def test_a_missing_or_bad_table_is_refused(self):
        with self.assertRaises(grade.TableMissing):
            grade.grade_colour([0.5, 0.5, 0.5], {"table": "not-here"})
        with self.assertRaises(grade.TableMissing):
            grade.grade_colour([0.5, 0.5, 0.5], {"table": "../madeup"})
        with open(os.path.join(self.folder, "short.cube"), "w") as f:
            f.write("LUT_3D_SIZE 3\n0 0 0\n")
        with self.assertRaises(ValueError):
            grade.read_cube(os.path.join(self.folder, "short.cube"))


if __name__ == "__main__":
    unittest.main()
