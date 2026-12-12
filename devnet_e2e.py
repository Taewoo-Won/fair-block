"""Real end-to-end settlement on devnet with two local keys (needs ~0.05 devnet SOL on the payer).

  SOLANA_RPC=https://api.devnet.solana.com python3 devnet_e2e.py <payer_keyfile.json>

payer = buyer (fee payer, nonce authority). Creates: a seller key, a test token (9 dp) minted to the
seller, a test 'USDC' (6 dp) minted to the buyer, a durable nonce; then the seller signs the Fair Block
settlement, the buyer signs later, it is sent and both balances are printed. Writes devnet_e2e_run.json.
"""
import base64, json, sys, time, soltx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey as K
from cryptography.hazmat.primitives import serialization as S


def newkey():
    k = K.generate()
    return k.private_bytes(S.Encoding.Raw, S.PrivateFormat.Raw, S.NoEncryption()), \
        soltx.b58e(k.public_key().public_bytes(S.Encoding.Raw, S.PublicFormat.Raw))


def send(payer, ixs, keys):
    bh = soltx.rpc("getLatestBlockhash", [])["value"]["blockhash"]
    msg, signers = soltx.compile_message(payer, ixs, bh)
    tx = base64.b64encode(soltx.cu16(len(signers)) + b"\0" * 64 * len(signers) + msg).decode()
    for s in signers:
        tx = soltx.sign_into(tx, s, keys[s])
    return confirm(soltx.rpc("sendTransaction", [tx, {"encoding": "base64"}]))


def confirm(sig):
    for _ in range(40):
        st = soltx.rpc("getSignatureStatuses", [[sig]])["value"][0]
        if st and st.get("confirmationStatus") in ("confirmed", "finalized"):
            if st.get("err"):
                raise RuntimeError(f"{sig} failed: {st['err']}")
            return sig
        time.sleep(1.5)
    raise RuntimeError(f"{sig} not confirmed")


def bal(owner, mint):
    v = soltx.rpc("getTokenAccountBalance", [soltx.ata(owner, mint)])["value"]
    return v["uiAmountString"]


raw = json.load(open(sys.argv[1]))
bseed, buyer = bytes(raw[:32]), soltx.b58e(bytes(raw[32:64]))
sseed, seller = newkey(); tseed, tok = newkey(); useed, usd = newkey(); nseed, nonce = newkey()
keys = {buyer: bseed, seller: sseed, tok: tseed, usd: useed, nonce: nseed}
rent_mint = soltx.rpc("getMinimumBalanceForRentExemption", [82])
rent_nonce = soltx.rpc("getMinimumBalanceForRentExemption", [soltx.NONCE_SPACE])
out = {"buyer": buyer, "seller": seller, "token_mint": tok, "usdc_mint": usd, "nonce": nonce, "tx": {}}
out["tx"]["setup_mints"] = send(buyer, soltx.create_mint_ixs(buyer, tok, 9, buyer, rent_mint)
                                + soltx.create_mint_ixs(buyer, usd, 6, buyer, rent_mint), keys)
out["tx"]["setup_balances"] = send(buyer, [soltx.create_ata_idem(buyer, seller, tok, soltx.TOKEN),
                                           soltx.mint_to_ix(tok, soltx.ata(seller, tok), buyer, 1_000_000 * 10 ** 9),
                                           soltx.create_ata_idem(buyer, buyer, usd, soltx.TOKEN),
                                           soltx.mint_to_ix(usd, soltx.ata(buyer, usd), buyer, 100_000 * 10 ** 6)], keys)
out["tx"]["nonce"] = send(buyer, soltx.create_nonce_ixs(buyer, nonce, buyer, rent_nonce), keys)
t = soltx.block_trade(seller, buyer, tok, 400_000 * 10 ** 9, 9, soltx.TOKEN, 24_000 * 10 ** 6, usd,
                      soltx.nonce_value(nonce), nonce=nonce)
tx = soltx.sign_into(t["tx_b64"], seller, sseed)          # seller signs first …
print("seller signed; waiting 90 s (longer than a blockhash lives) before the buyer signs")
time.sleep(90)                                            # … buyer signs later: durable nonce keeps it valid
tx = soltx.sign_into(tx, buyer, bseed)
out["tx"]["settlement"] = confirm(soltx.rpc("sendTransaction", [tx, {"encoding": "base64"}]))
out["after"] = {"seller_token": bal(seller, tok), "buyer_token": bal(buyer, tok),
                "seller_usdc": bal(seller, usd), "buyer_usdc": bal(buyer, usd)}
json.dump(out, open("devnet_e2e_run.json", "w"), indent=1)
print(json.dumps(out, indent=1))
