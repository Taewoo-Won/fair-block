"""Live check: build a Fair Block trade between two real mainnet wallets and simulate it
(sigVerify off, so no keys are needed). Proves account derivation + instruction layout."""
import json, sys, time, soltx
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
mint, seller, buyer, qty, usdc = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4]), float(sys.argv[5])
prog, dec = soltx.mint_meta(mint)
for owner, m, p in ((seller, mint, prog), (buyer, USDC, soltx.TOKEN)):
    time.sleep(1)
    accs = soltx.rpc("getTokenAccountsByOwner", [owner, {"mint": m}, {"encoding": "jsonParsed"}])["value"]
    print("ata match", owner[:6], m[:6], soltx.ata(owner, m, p) in [a["pubkey"] for a in accs])
bh = soltx.rpc("getLatestBlockhash", [])["value"]["blockhash"]
t = soltx.block_trade(seller, buyer, mint, int(qty * 10 ** dec), dec, prog, int(usdc * 1e6), USDC, bh)
print("signers", t["signers"])
time.sleep(1)
r = soltx.rpc("simulateTransaction", [t["tx_b64"], {"encoding": "base64", "sigVerify": False,
             "replaceRecentBlockhash": True, "innerInstructions": False}])["value"]
print(json.dumps({"err": r["err"], "units": r.get("unitsConsumed"), "logs": (r.get("logs") or [])[-6:]}, indent=1))
