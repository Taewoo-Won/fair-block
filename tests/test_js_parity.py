"""The browser build (web/fairblock.js, used by the hosted static page) must produce the exact
bytes soltx.py produces — soltx's transaction already passed a mainnet simulation.
Runs the JS in headless Chromium (Playwright); skipped if Playwright is not installed."""
import base64, json, os, sys, unittest
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
import soltx

USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
MINT = "6GmAFSYs4gk3FDao5FzzySQpPZaWsa4rUJHacpMpUNgx"
SELLER = "CQ42R8uRiBFUhka99Ux3ahpqkWi1b6s9PiWbg4NJsEi5"
BUYER = "9p6HwJw3D7MegPrvTRVp9NdCd1qypn3Ga3stzpdZrNDT"
NONCE = "3yZVBT1EJdoFJUShFmb1B6cJS1K7x5NpZjjEKGwa6NjL"
BH = "4uQeVj5tqViQh7yWWGStvkEG1Zmhx6uasJtWCJziofM"

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.br = cls.pw.chromium.launch()
        cls.pg = cls.br.new_page()
        # crypto.subtle needs a secure context (https or localhost), like the hosted page
        cls.pg.route("https://fairblock.test/**", lambda r: r.fulfill(body="<!doctype html><title>t</title>", content_type="text/html"))
        cls.pg.goto("https://fairblock.test/")
        cls.pg.add_script_tag(path=os.path.join(HERE, "..", "web", "fairblock.js"))

    @classmethod
    def tearDownClass(cls):
        cls.br.close(); cls.pw.stop()

    def js(self, expr):
        return self.pg.evaluate(expr)

    def test_b58_and_ata(self):
        for owner, mint in ((SELLER, MINT), (BUYER, USDC), (SELLER, USDC)):
            self.assertEqual(self.js(f"FB.ata('{owner}','{mint}')"), soltx.ata(owner, mint))
        self.assertEqual(self.js(f"FB.b58e(FB.b58d('{soltx.SYSTEM}'))"), soltx.SYSTEM)

    def test_block_trade_same_bytes(self):
        for nonce in (None, NONCE):
            py = soltx.block_trade(SELLER, BUYER, MINT, 1637804123456, 9, soltx.TOKEN, 100_000_250_000, USDC, BH, nonce=nonce)
            n = "null" if nonce is None else f"'{nonce}'"
            js = self.js(f"FB.blockTrade('{SELLER}','{BUYER}','{MINT}',1637804123456n,9,'{soltx.TOKEN}',100000250000n,'{USDC}','{BH}',{n})")
            self.assertEqual(js["tx_b64"], py["tx_b64"], f"nonce={nonce}")
            self.assertEqual(js["signers"], py["signers"])

    def test_nonce_ixs_same_bytes(self):
        py_msg, _ = soltx.compile_message(BUYER, soltx.create_nonce_ixs(BUYER, NONCE, BUYER, 1447680), BH)
        js = self.js(f"FB.b64(FB.compileMessage('{BUYER}', FB.createNonceIxs('{BUYER}','{NONCE}','{BUYER}',1447680),'{BH}').msg)")
        self.assertEqual(js, base64.b64encode(py_msg).decode())

    def test_nonce_signed_in_browser(self):
        """buildNonce makes the one-off nonce key with WebCrypto Ed25519 and signs its slot."""
        def rpc(route):
            m = json.loads(route.request.post_data)["method"]
            res = {"getMinimumBalanceForRentExemption": 1447680,
                   "getLatestBlockhash": {"value": {"blockhash": BH}}}[m]
            route.fulfill(body=json.dumps({"jsonrpc": "2.0", "id": 1, "result": res}), content_type="application/json")
        self.pg.route("https://rpc.test/", rpc)
        d = self.js(f"(FB.cfg.rpc='https://rpc.test/', FB.buildNonce({{buyer:'{BUYER}', events:[]}}))")
        t = d["nonce_tx"]
        tx = base64.b64decode(t["tx_b64"]); n = tx[0]; msg = tx[1 + 64 * n:]
        self.assertEqual(t["signers"], [BUYER, t["address"]])
        self.assertEqual(tx[1:65], b"\0" * 64)                      # buyer slot left for the wallet
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        Ed25519PublicKey.from_public_bytes(soltx.pk(t["address"])).verify(tx[65:129], msg)
        py_msg, _ = soltx.compile_message(BUYER, soltx.create_nonce_ixs(BUYER, t["address"], BUYER, 1447680), BH)
        self.assertEqual(msg, py_msg)

    def test_link_roundtrip(self):
        d = {"id": "abc", "symbol": "ÜNI", "qty": 1.5, "tx": {"tx_b64": "AAA+/="}}
        self.assertEqual(self.js(f"FB.fromLink(FB.toLink({json.dumps(d)}))"), d)

    def test_explain_matches_server(self):
        d = {"seller": SELLER, "buyer": BUYER, "mint": MINT, "qty": 300, "usdc": 18.5, "symbol": "STONK"}
        err = {"InstructionError": [2, "IncorrectProgramId"]}
        js = self.js(f"FB.explain({json.dumps(err)}, {json.dumps(d)}, false, null, async a => false)")
        self.assertEqual(js, "seller has no STONK token account (holds none) — nothing would move")
        import server
        for e in ("AccountNotFound", err):
            self.assertEqual(self.js(f"FB.explain({json.dumps(e)}, {json.dumps(d)}, false, null, async a => false)"),
                             server.explain(e, d, False, None, has_account=lambda a: False))


if __name__ == "__main__":
    unittest.main()
