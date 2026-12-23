import unittest

from niakvio_brain_llm.strict_counts import trusted_count


class TrustedCountTests(unittest.TestCase):
    def test_json_integer_counts(self):
        self.assertEqual(trusted_count(0), 0)
        self.assertEqual(trusted_count(1), 1)
        self.assertEqual(trusted_count(18), 18)
        self.assertEqual(trusted_count(20000), 10000)
        self.assertEqual(trusted_count(-2), 0)

    def test_rejects_coercible_but_untrusted_values(self):
        for value in (True, False, 2.5, 2.0, "2", "", None, [], {}, -1.5):
            with self.subTest(value=value):
                self.assertEqual(trusted_count(value), 0)


if __name__ == "__main__":
    unittest.main()
