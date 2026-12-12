"""Fair Block — fair-price band for a large OTC trade of a Solana token.

For a block of `size_usd` (at mark), measure with live Jupiter quotes what the seller
would get dumping it into the pools and what a buyer would pay buying the same size
from the pools. Any OTC price inside [sell_px, buy_px] leaves both sides better off
than the pools; the band, the CoinGecko mark and both savings are shown as evidence.
"""
import json, sys, time, urllib.parse
from exitprice import _get, token_info, jupiter_exit, USDC


def jupiter_buy(mint, usdc_raw):
    q = _get("https://lite-api.jup.ag/swap/v1/quote?" + urllib.parse.urlencode(
        {"inputMint": USDC, "outputMint": mint, "amount": str(usdc_raw), "slippageBps": 5000}))
    return int(q["outAmount"]), float(q.get("priceImpactPct") or 0)


def jupiter_buy_exact(mint, qty_raw):
    """USDC needed to buy exactly qty_raw of the token from the pools (ExactOut)."""
    q = _get("https://lite-api.jup.ag/swap/v1/quote?" + urllib.parse.urlencode(
        {"inputMint": USDC, "outputMint": mint, "amount": str(qty_raw), "swapMode": "ExactOut", "slippageBps": 5000}))
    return int(q["inAmount"]) / 1e6, float(q.get("priceImpactPct") or 0)


def band(mint, size_usd):
    info = token_info(mint)
    mark, dec = info["price_usd"], info["decimals"]
    qty_raw = int(size_usd / mark * 10 ** dec)
    qty = qty_raw / 10 ** dec
    sell_usd, sell_imp, _ = jupiter_exit(mint, qty_raw)
    time.sleep(1.2)
    try:                                     # same quantity both ways (ExactOut)
        cost_usd, buy_imp = jupiter_buy_exact(mint, qty_raw); buy_mode = "exact_out"
        buy_px = cost_usd / qty
    except Exception:                        # some routes have no ExactOut: same USD instead
        got_raw, buy_imp = jupiter_buy(mint, int(size_usd * 1e6)); buy_mode = "exact_in_usd"
        buy_px = size_usd / (got_raw / 10 ** dec)
    sell_px = sell_usd / qty
    otc_px = (sell_px + buy_px) / 2          # default proposal: middle of the band
    return {"mint": mint, "symbol": info["symbol"], "size_usd": size_usd, "mark_usd": mark,
            "sell_px": sell_px, "buy_px": buy_px, "band_width_pct": round(100 * (buy_px - sell_px) / mark, 2),
            "mark_in_band": sell_px <= mark <= buy_px, "otc_px": otc_px,
            "seller_saves_usd": round((otc_px - sell_px) * qty, 2),
            "buyer_saves_usd": round((buy_px - otc_px) * qty, 2),
            "jup_impact_pct": {"sell": sell_imp, "buy": buy_imp}, "buy_mode": buy_mode}


if __name__ == "__main__":
    size = float(sys.argv[1])
    for m in sys.argv[2:]:
        try:
            print(json.dumps(band(m, size), ensure_ascii=False))
        except Exception as e:
            print(json.dumps({"mint": m, "error": str(e)[:200]}))
        time.sleep(2.5)
