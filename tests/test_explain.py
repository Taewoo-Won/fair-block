"""Settlement-failure reasons must name the side that is short, whatever error code the Token program returns
(12/04: a seller with no account for a Token-2022 mint came back as IncorrectProgramId and the UI showed the raw code)."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server

D = {"seller": "CQ42R8uRiBFUhka99Ux3ahpqkWi1b6s9PiWbg4NJsEi5", "buyer": "3yZVBT1EJdoFJUShFmb1B6cJS1K7x5NpZjjEKGwa6NjL",
     "mint": "6GmAFSYs4gk3FDao5FzzySQpPZaWsa4rUJHacpMpUNgx", "symbol": "SI", "qty": 5250790.9, "usdc": 106501.27}


class T(unittest.TestCase):
    def test_missing_seller_account_any_code(self):
        r = server.explain({"InstructionError": [2, "IncorrectProgramId"]}, D, False, has_account=lambda a: False)
        self.assertIn("seller has no SI token account", r)

    def test_seller_short(self):
        r = server.explain({"InstructionError": [2, {"Custom": 1}]}, D, False, has_account=lambda a: True)
        self.assertIn("seller does not hold", r)

    def test_buyer_short_with_nonce(self):
        r = server.explain({"InstructionError": [4, {"Custom": 1}]}, D, True, has_account=lambda a: True)
        self.assertIn("buyer does not hold 106,501.27 USDC", r)

    def test_ok(self):
        self.assertEqual(server.explain(None, D, False), "both legs would succeed")


if __name__ == "__main__":
    unittest.main()
