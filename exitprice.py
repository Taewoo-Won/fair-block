"""Exit Price — estimate what a Solana token position is worth if sold now.

Model: each pool is treated as constant-product; an optimal split across pools that
share the same marginal price behaves like one pool with the summed reserves.
Every estimate is checked against a live Jupiter quote for the same size.

Data: GeckoTerminal/Coingecko onchain API (pools, token info). Set COINGECKO_API_KEY to
use pro-api.coingecko.com; without it the public GeckoTerminal API is used (low rate).
"""
import json, os, sys, time, urllib.request, urllib.parse

USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
UA = {"User-Agent": "exit-price/0.1", "Accept": "application/json"}


def _get(url, headers=None):
    h = dict(UA); h.update(headers or {})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:
                time.sleep(3 + 5 * attempt); continue
            raise


def cg(path):
    key = os.environ.get("COINGECKO_API_KEY")
    if key:
        return _get("https://pro-api.coingecko.com/api/v3/onchain" + path, {"x-cg-pro-api-key": key})
    return _get("https://api.geckoterminal.com/api/v2" + path)


def token_info(mint):
    a = cg(f"/networks/solana/tokens/{mint}")["data"]["attributes"]
    return {"symbol": a.get("symbol"), "decimals": int(a["decimals"]),
            "price_usd": float(a["price_usd"] or 0)}


def pools(mint, max_pools=20):
    """Pools holding the token, with the USD depth on the token's side."""
    out = []
    d = cg(f"/networks/solana/tokens/{mint}/pools?page=1")
    for p in d.get("data", [])[:max_pools]:
        a, rel = p["attributes"], p["relationships"]
        reserve = float(a.get("reserve_in_usd") or 0)
        if reserve <= 0:
            continue
        side = "base" if rel["base_token"]["data"]["id"].endswith(mint) else "quote"
        price = float(a.get(f"{side}_token_price_usd") or 0)
        out.append({"pool": a["address"], "name": a["name"], "dex": rel["dex"]["data"]["id"],
                    "reserve_usd": reserve, "token_price_usd": price})
    return out


def model_exit(size_usd, pool_list, fee=0.0025):
    """USD received selling size_usd (at mark) split optimally over CPMM pools."""
    depth = sum(p["reserve_usd"] / 2 for p in pool_list)  # token-side USD
    if depth <= 0:
        return 0.0
    return (1 - fee) * depth * size_usd / (depth + size_usd)


def jupiter_exit(mint, amount_raw):
    q = _get("https://lite-api.jup.ag/swap/v1/quote?" + urllib.parse.urlencode(
        {"inputMint": mint, "outputMint": USDC, "amount": str(amount_raw), "slippageBps": 5000}))
    return int(q["outAmount"]) / 1e6, float(q.get("priceImpactPct") or 0), len(q.get("routePlan", []))


def check(mint, sizes_usd=(1_000, 10_000, 100_000)):
    info = token_info(mint)
    pl = pools(mint)
    rows = []
    for s in sizes_usd:
        amount_raw = int(s / info["price_usd"] * 10 ** info["decimals"])
        m = model_exit(s, pl)
        try:
            j, impact, hops = jupiter_exit(mint, amount_raw)
        except Exception as e:  # no route
            j, impact, hops = None, None, 0
        rows.append({"size_usd": s, "model_usd": round(m, 2), "jupiter_usd": None if j is None else round(j, 2),
                     "model_err_pct": None if not j else round(100 * (m - j) / j, 2),
                     "haircut_pct_jup": None if j is None else round(100 * (1 - j / s), 2),
                     "jup_impact_pct": impact, "route_legs": hops})
        time.sleep(1.2)
    return {"mint": mint, **info, "pools": len(pl),
            "depth_usd": round(sum(p["reserve_usd"] / 2 for p in pl), 0), "rows": rows}


if __name__ == "__main__":
    for m in sys.argv[1:]:
        print(json.dumps(check(m), ensure_ascii=False))
        time.sleep(2)
