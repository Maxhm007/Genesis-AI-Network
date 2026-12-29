import unittest

from gene_phone_proof import expression_tree, check_expression


class ProofTests(unittest.TestCase):
    def test_baseline_fails(self):
        self.assertGreater(check_expression("minutes // block_size")["failed"], 0)

    def test_reference_solution_passes(self):
        result = check_expression("(minutes + block_size - 1) // block_size")
        self.assertEqual(result, {"cases": 852, "failed": 0, "examples": []})

    def test_disallowed_generated_code_is_rejected(self):
        for value in ("print(minutes)", "minutes ** block_size", "minutes.attr", "True", "obj[0]", "minutes\n0"):
            with self.subTest(value=value), self.assertRaises((ValueError, SyntaxError)):
                expression_tree(value)

    def test_arithmetic_fault_is_a_failed_test(self):
        self.assertGreater(check_expression("minutes // (block_size - block_size)")["failed"], 0)


if __name__ == "__main__":
    unittest.main()
