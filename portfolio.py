"""Exit Price — whole-wallet view: marked value vs. what each holding fetches if sold now.

Holdings come from Solana RPC (getTokenAccountsByOwner, SPL Token + Token-2022).
Mark price from Coingecko onchain data; exit value from a live Jupiter quote for the
full balance (the reference number), with the pool model shown next to it.
If model and quote disagree by more than 10%, the row is flagged low-confidence.
"""
import json, os, sys, time
import exitprice as X

RPC = os.environ.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
PROGRAMS = ["TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"]
LOW_CONF_PCT = 10.0


def rpc(method, params):
    import urllib.request
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(RPC, data=body, headers={"Content-Type": "application/json", **X.UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        out = json.load(r)
    if "error" in out:
        raise RuntimeError(out["error"])
    return out["result"]


def holdings(owner):
    """{mint: (raw_amount, decimals)} for non-zero token balances."""
    acc = {}
    for prog in PROGRAMS:
        res = rpc("getTokenAccountsByOwner", [owner, {"programId": prog}, {"encoding": "jsonParsed"}])
        for v in res["value"]:
            info = v["account"]["data"]["parsed"]["info"]
            amt = info["tokenAmount"]
            raw = int(amt["amount"])
            if raw > 0:
                old = acc.get(info["mint"], (0, amt["decimals"]))
                acc[info["mint"]] = (old[0] + raw, amt["decimals"])
    return acc


def row(mint, raw, decimals):
    info = X.token_info(mint)
    qty = raw / 10 ** decimals
    mark = qty * info["price_usd"]
    pl = X.pools(mint)
    model = X.model_exit(mark, pl) if mark > 0 else 0.0
    try:
        jup, impact, legs = X.jupiter_exit(mint, raw)
    except Exception:
        jup, impact, legs = None, None, 0
    err = None if not jup else 100 * (model - jup) / jup
    return {"mint": mint, "symbol": info["symbol"], "qty": qty, "price_usd": info["price_usd"],
            "mark_usd": round(mark, 2), "exit_usd": None if jup is None else round(jup, 2),
            "haircut_pct": None if (jup is None or mark <= 0) else round(100 * (1 - jup / mark), 2),
            "model_usd": round(model, 2), "model_err_pct": None if err is None else round(err, 1),
            "low_confidence": jup is None or (err is not None and abs(err) > LOW_CONF_PCT),
            "pools": len(pl), "route_legs": legs}


def batch_prices(mints, chunk=30, pause=2.0):
    """Mark prices for many mints in few calls (Coingecko onchain simple token_price)."""
    out = {}
    for i in range(0, len(mints), chunk):
        part = mints[i:i + chunk]
        d = X.cg("/simple/networks/solana/token_price/" + ",".join(part))
        for m, v in (d.get("data", {}).get("attributes", {}).get("token_prices") or {}).items():
            if v is not None:
                out[m] = float(v)
        time.sleep(pause)
    return out


def portfolio(owner, min_mark_usd=1.0, pause=2.0, max_tokens=15):
    held = holdings(owner)
    prices = batch_prices([m for m in held if m != X.USDC])
    valued = sorted(((raw / 10 ** dec * prices.get(m, 0.0), m) for m, (raw, dec) in held.items() if m != X.USDC), reverse=True)
    rows, skipped = [], []
    if X.USDC in held:
        u = held[X.USDC][0] / 1e6
        rows.append({"mint": X.USDC, "symbol": "USDC", "qty": u, "mark_usd": round(u, 2),
                     "exit_usd": round(u, 2), "haircut_pct": 0.0, "low_confidence": False})
    for mark, mint in valued:
        if mark < min_mark_usd or len(rows) >= max_tokens:
            skipped.append({"mint": mint, "mark_usd": round(mark, 2),
                            "why": "no_price" if mint not in prices else ("dust" if mark < min_mark_usd else "max_tokens")})
            continue
        raw, dec = held[mint]
        try:
            rows.append(row(mint, raw, dec))
        except Exception as e:
            skipped.append({"mint": mint, "why": type(e).__name__})
        time.sleep(pause)
    mark = sum(r["mark_usd"] for r in rows)
    exitv = sum(r["exit_usd"] or 0 for r in rows)
    return {"owner": owner, "tokens_held": len(held), "mark_usd": round(mark, 2), "exit_usd": round(exitv, 2),
            "hidden_haircut_pct": None if mark <= 0 else round(100 * (1 - exitv / mark), 2),
            "rows": sorted(rows, key=lambda r: -(r["mark_usd"])),
            "skipped_count": len(skipped), "skipped_value_usd": round(sum(s.get("mark_usd", 0) for s in skipped), 2),
            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


if __name__ == "__main__":
    print(json.dumps(portfolio(sys.argv[1]), ensure_ascii=False, indent=1))
