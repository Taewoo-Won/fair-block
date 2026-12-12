"""Live check: simulate creating a durable-nonce account for the buyer on mainnet (no keys, sigVerify off)."""
import base64, json, sys, soltx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as S
buyer = sys.argv[1]
nonce = soltx.b58e(Ed25519PrivateKey.generate().public_key().public_bytes(S.Encoding.Raw, S.PublicFormat.Raw))
lam = soltx.rpc("getMinimumBalanceForRentExemption", [soltx.NONCE_SPACE])
bh = soltx.rpc("getLatestBlockhash", [])["value"]["blockhash"]
msg, signers = soltx.compile_message(buyer, soltx.create_nonce_ixs(buyer, nonce, buyer, lam), bh)
tx = soltx.cu16(len(signers)) + b"\0" * 64 * len(signers) + msg
r = soltx.rpc("simulateTransaction", [base64.b64encode(tx).decode(), {"encoding": "base64", "sigVerify": False,
             "replaceRecentBlockhash": True}])["value"]
print(json.dumps({"rent_lamports": lam, "signers": signers, "err": r["err"], "units": r.get("unitsConsumed"),
                  "logs": (r.get("logs") or [])[-4:]}, indent=1))
