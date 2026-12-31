"""Reading a helper's error output while it runs (last_words.py)."""
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import last_words  # noqa: E402


class LastWordsTest(unittest.TestCase):
    def test_a_program_that_says_a_lot_ends_and_its_end_is_kept(self):
        process = subprocess.Popen([sys.executable, "-c", "import sys; sys.stderr.write('x' * 500000 + 'the reason')"],
                                   stderr=subprocess.PIPE)
        self.addCleanup(process.kill)
        words = last_words.LastWords(process.stderr)
        self.assertEqual(process.wait(timeout=10), 0)
        self.assertTrue(words.text().endswith("xthe reason"))
        self.assertEqual(len(words.text(20)), 20)
        words.close()
        self.assertTrue(process.stderr.closed)


if __name__ == "__main__":
    unittest.main()
