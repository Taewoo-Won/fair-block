"""Model-vs-Jupiter error table over trending Solana tokens (README evidence)."""
import json, time, sys
import exitprice as ep

d = ep.cg("/networks/solana/trending_pools?page=1")
seen, mints = set(), []
for p in d["data"]:
    tid = p["relationships"]["base_token"]["data"]["id"].split("_", 1)[1]
    if tid in seen or tid in (ep.USDC, "So11111111111111111111111111111111111111112"):
        continue
    seen.add(tid); mints.append(tid)
n = int(sys.argv[1]) if len(sys.argv) > 1 else 12
out = []
for m in mints[:n]:
    try:
        r = ep.check(m)
    except Exception as e:
        r = {"mint": m, "error": str(e)[:200]}
    out.append(r); print(json.dumps(r), flush=True)
    time.sleep(4)
json.dump({"at_utc": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()), "tokens": out},
          open("errtable_run.json", "w"), indent=1)
