import unittest, sqlite3
from nexus_cbc import g11, db

class G11(unittest.TestCase):
    def test_codes(self):
        self.assertTrue(g11._is_code("1.1", None)); self.assertTrue(g11._is_code("1.1.2", None)); self.assertFalse(g11._is_code("Learner", None))
        self.assertEqual(g11._fix_code(".9.2.2"), "9.2.2")
    def test_allocation_api(self):
        self.assertTrue(callable(g11.allocate_lessons) and callable(g11.allocate_if_missing))

if __name__ == "__main__": unittest.main()
