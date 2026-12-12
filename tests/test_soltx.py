import base64, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import soltx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as S

USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
MINT = "6GmAFSYs4gk3FDao5FzzySQpPZaWsa4rUJHacpMpUNgx"


def key():
    k = Ed25519PrivateKey.generate()
    return k, soltx.b58e(k.public_key().public_bytes(S.Encoding.Raw, S.PublicFormat.Raw))


class T(unittest.TestCase):
    def test_b58_roundtrip(self):
        for s in (soltx.TOKEN, soltx.SYSTEM, USDC):
            self.assertEqual(soltx.b58e(soltx.b58d(s)), s)

    def test_ata_known(self):  # recorded from mainnet getTokenAccountsByOwner (sim_check_1204.txt)
        self.assertFalse(soltx.on_curve(soltx.pk(soltx.ata("CQ42R8uRiBFUhka99Ux3ahpqkWi1b6s9PiWbg4NJsEi5", MINT))))
        self.assertTrue(soltx.on_curve(soltx.pk("CQ42R8uRiBFUhka99Ux3ahpqkWi1b6s9PiWbg4NJsEi5")))

    def test_both_must_sign(self):
        (ks, seller), (kb, buyer) = key(), key()
        t = soltx.block_trade(seller, buyer, MINT, 10, 9, soltx.TOKEN, 5, USDC, soltx.SYSTEM)
        msg = base64.b64decode(t["message_b64"])
        self.assertEqual(msg[0], 2)                      # two required signatures
        self.assertEqual(t["signers"], [buyer, seller])  # fee payer (buyer) first
        tx = bytearray(base64.b64decode(t["tx_b64"]))
        self.assertEqual(tx[0], 2)
        for i, k in enumerate((kb, ks)):                 # each side signs the same message bytes
            tx[1 + 64 * i: 65 + 64 * i] = k.sign(msg)
        self.assertEqual(bytes(tx[129:]), msg)
        kb.public_key().verify(bytes(tx[1:65]), msg)
        ks.public_key().verify(bytes(tx[65:129]), msg)

    def test_durable_nonce_first(self):  # AdvanceNonceAccount must be instruction 0
        (ks, seller), (kb, buyer), (kn, nonce) = key(), key(), key()
        t = soltx.block_trade(seller, buyer, MINT, 10, 9, soltx.TOKEN, 5, USDC, soltx.SYSTEM, nonce=nonce)
        msg = base64.b64decode(t["message_b64"])
        nkeys = msg[3]
        keys = [soltx.b58e(msg[4 + 32 * i: 36 + 32 * i]) for i in range(nkeys)]
        body = msg[4 + 32 * nkeys + 32:]
        self.assertEqual(body[0], 5)                         # five instructions
        self.assertEqual(keys[body[1]], soltx.SYSTEM)        # first = System program
        n_acc = body[2]
        self.assertEqual(keys[body[3]], nonce)
        self.assertEqual(body[3 + n_acc: 3 + n_acc + 5], bytes([4, 4, 0, 0, 0]))
        self.assertEqual(t["signers"], [buyer, seller])      # nonce authority = buyer, no third signer

    def test_create_nonce_layout(self):
        (kb, buyer), (kn, nonce) = key(), key()
        ixs = soltx.create_nonce_ixs(buyer, nonce, buyer, 1447680)
        self.assertEqual(ixs[0][2][:4], bytes([0, 0, 0, 0]))
        self.assertEqual(len(ixs[0][2]), 4 + 8 + 8 + 32)
        self.assertEqual(ixs[1][2], bytes([6, 0, 0, 0]) + soltx.pk(buyer))

    def test_mint_layout(self):
        (ka, auth), (km, mint) = key(), key()
        c, init = soltx.create_mint_ixs(auth, mint, 6, auth, 1461600)
        self.assertEqual(c[2][:4] + c[2][12:20], bytes([0, 0, 0, 0]) + (82).to_bytes(8, "little"))
        self.assertEqual(c[2][20:], soltx.pk(soltx.TOKEN))
        self.assertEqual(init[2], bytes([20, 6]) + soltx.pk(auth) + bytes([0]))
        m = soltx.mint_to_ix(mint, soltx.ata(auth, mint), auth, 5)
        self.assertEqual(m[2], bytes([7]) + (5).to_bytes(8, "little"))


if __name__ == "__main__":
    unittest.main()
