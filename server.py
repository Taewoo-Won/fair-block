"""Fair Block server — Python standard library only.  python3 server.py  → http://localhost:8787

API keys stay here (COINGECKO_API_KEY, SOLANA_RPC); the browser never sees them.
Deals are kept in deals/<id>.json so a restart keeps the evidence trail.
"""
import base64, json, os, re, secrets, time, urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import fairband, soltx
from exitprice import token_info, USDC

HERE = os.path.dirname(os.path.abspath(__file__))
DEALS = os.path.join(HERE, "deals")
os.makedirs(DEALS, exist_ok=True)
ADDR = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
_band_cache = {}


def band_cached(mint, size_usd):
    k = (mint, round(size_usd, 2))
    hit = _band_cache.get(k)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    b = fairband.band(mint, size_usd); b["measured_at"] = int(time.time())
    _band_cache[k] = (time.time(), b)
    return b


def deal_path(i):
    if not re.fullmatch(r"[a-z0-9]{10}", i):
        raise ValueError("bad deal id")
    return os.path.join(DEALS, i + ".json")


def load(i):
    with open(deal_path(i)) as f:
        return json.load(f)


def save(d):
    with open(deal_path(d["id"]), "w") as f:
        json.dump(d, f, indent=1)


def create_deal(body):
    mint, seller, buyer = body["mint"], body["seller"], body["buyer"]
    for a in (mint, seller, buyer):
        if not ADDR.match(a):
            raise ValueError("bad address")
    qty, price = float(body["qty"]), float(body["price_usd"])
    info = token_info(mint)
    b = band_cached(mint, qty * info["price_usd"])
    d = {"id": secrets.token_hex(5), "created": int(time.time()), "mint": mint, "symbol": info["symbol"],
         "seller": seller, "buyer": buyer, "qty": qty, "price_usd": price, "usdc": round(qty * price, 6),
         "band": b, "in_band": b["sell_px"] <= price <= b["buy_px"],
         "seller_saves_usd": round((price - b["sell_px"]) * qty, 2),
         "buyer_saves_usd": round((b["buy_px"] - price) * qty, 2), "status": "open", "events": []}
    save(d)
    return d


def build_nonce(d):
    """Durable nonce for the deal: the server makes a one-off nonce keypair, signs its slot, forgets
    the key; the buyer (nonce authority + fee payer) signs and it is sent. Then signatures never expire."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization as S
    k = Ed25519PrivateKey.generate()
    seed = k.private_bytes(S.Encoding.Raw, S.PrivateFormat.Raw, S.NoEncryption())
    addr = soltx.b58e(k.public_key().public_bytes(S.Encoding.Raw, S.PublicFormat.Raw))
    lam = soltx.rpc("getMinimumBalanceForRentExemption", [soltx.NONCE_SPACE])
    bh = soltx.rpc("getLatestBlockhash", [])["value"]["blockhash"]
    msg, signers = soltx.compile_message(d["buyer"], soltx.create_nonce_ixs(d["buyer"], addr, d["buyer"], lam), bh)
    tx = base64.b64encode(soltx.cu16(len(signers)) + b"\0" * 64 * len(signers) + msg).decode()
    d["nonce_tx"] = {"tx_b64": soltx.sign_into(tx, addr, seed), "signers": signers, "address": addr, "rent_lamports": lam}
    d["events"].append({"t": int(time.time()), "e": "nonce tx built", "nonce": addr})
    save(d)
    return d


def _has_account(addr):
    return soltx.rpc("getAccountInfo", [addr, {"encoding": "base64"}])["value"] is not None


def explain(err, d, has_nonce, prog=None, has_account=None):
    """Plain-language reason for a failed settlement simulation.

    Leg 2 = token seller->buyer, leg 3 = USDC buyer->seller. Whatever the program error
    (insufficient funds = Custom 1, or IncorrectProgramId / uninitialized when the source token
    account does not exist), we look at the source account itself instead of trusting the code."""
    if not err:
        return "both legs would succeed"
    if err == "AccountNotFound":          # fee payer (buyer) has never held SOL on this network
        return "buyer wallet has no SOL on this network to pay the fee — nothing would move"
    try:
        idx, code = err["InstructionError"]
    except (TypeError, KeyError, ValueError):
        return f"simulation failed: {err}"
    leg = idx - (1 if has_nonce else 0)
    if leg in (2, 3):
        has_account = has_account or _has_account
        who, owner, mint, amt, sym, p = (("seller", d["seller"], d["mint"], f"{d['qty']:,}", d["symbol"], prog or soltx.TOKEN)
                                         if leg == 2 else ("buyer", d["buyer"], USDC, f"{d['usdc']:,}", "USDC", soltx.TOKEN))
        try:
            exists = has_account(soltx.ata(owner, mint, p))
        except Exception:
            exists = None
        if exists is False:
            return f"{who} has no {sym} token account (holds none) — nothing would move"
        if code == {"Custom": 1} or exists:
            return f"{who} does not hold {amt} {sym} — nothing would move"
    return f"instruction {idx} failed: {code}"


def build_tx(d):
    prog, dec = soltx.mint_meta(d["mint"])
    nonce = (d.get("nonce_tx") or {}).get("address") if (d.get("nonce_tx") or {}).get("signature") else None
    bh = soltx.nonce_value(nonce) if nonce else soltx.rpc("getLatestBlockhash", [])["value"]["blockhash"]
    t = soltx.block_trade(d["seller"], d["buyer"], d["mint"], int(round(d["qty"] * 10 ** dec)), dec, prog,
                          int(round(d["usdc"] * 1e6)), USDC, bh, nonce=nonce)
    t["durable_nonce"] = nonce
    sim = soltx.rpc("simulateTransaction", [t["tx_b64"], {"encoding": "base64", "sigVerify": False}])["value"]
    t["simulation"] = {"err": sim["err"], "units": sim.get("unitsConsumed"), "why": explain(sim["err"], d, bool(nonce), prog)}
    d["tx"] = t; d["status"] = "signing"; d["events"].append({"t": int(time.time()), "e": "tx built", "sim_err": sim["err"]})
    save(d)
    return d


def add_signed(d, signed_b64, which="tx"):
    """Merge a wallet-signed copy into the deal transaction (message bytes must be identical)."""
    t = d[which]
    mine = bytearray(base64.b64decode(t["tx_b64"]))
    got = base64.b64decode(signed_b64)
    n = mine[0]
    if got[1 + 64 * n:] != mine[1 + 64 * n:]:
        raise ValueError("wallet changed the transaction")
    for i in range(n):
        sig = got[1 + 64 * i: 65 + 64 * i]
        if sig != b"\0" * 64:
            mine[1 + 64 * i: 65 + 64 * i] = sig
    t["tx_b64"] = base64.b64encode(bytes(mine)).decode()
    signed = [t["signers"][i] for i in range(n) if mine[1 + 64 * i: 65 + 64 * i] != b"\0" * 64]
    t["signed_by"] = signed
    if len(signed) == n:
        sig = soltx.rpc("sendTransaction", [t["tx_b64"], {"encoding": "base64"}])
        t["signature"] = sig
        if which == "tx":
            d["status"] = "sent"; d["signature"] = sig
        d["events"].append({"t": int(time.time()), "e": which + " sent", "sig": sig})
    save(d)
    return d


class H(BaseHTTPRequestHandler):
    def _send(self, code, obj, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def _body(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")

    def do_GET(self):
        u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query))
        try:
            if u.path in ("/", "/index.html") or u.path.startswith("/deal/"):
                with open(os.path.join(HERE, "web", "index.html"), "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if u.path.endswith("/fairblock.js"):
                with open(os.path.join(HERE, "web", "fairblock.js"), "rb") as f:
                    return self._send(200, f.read(), "text/javascript; charset=utf-8")
            if u.path == "/api/band":
                return self._send(200, band_cached(q["mint"], float(q["size_usd"])))
            if u.path.startswith("/api/deal/"):
                return self._send(200, load(u.path.split("/")[3]))
            self._send(404, {"error": "not found"})
        except Exception as e:
            self._send(400, {"error": str(e)[:300]})

    def do_POST(self):
        parts = urllib.parse.urlparse(self.path).path.strip("/").split("/")
        try:
            if parts == ["api", "deal"]:
                return self._send(200, create_deal(self._body()))
            if len(parts) == 4 and parts[:2] == ["api", "deal"] and parts[3] == "tx":
                return self._send(200, build_tx(load(parts[2])))
            if len(parts) == 4 and parts[:2] == ["api", "deal"] and parts[3] == "nonce":
                return self._send(200, build_nonce(load(parts[2])))
            if len(parts) == 4 and parts[:2] == ["api", "deal"] and parts[3] == "sign":
                b = self._body()
                which = "nonce_tx" if b.get("which") == "nonce" else "tx"
                return self._send(200, add_signed(load(parts[2]), b["signed_b64"], which))
            self._send(404, {"error": "not found"})
        except Exception as e:
            self._send(400, {"error": str(e)[:300]})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8787))
    print(f"Fair Block on http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
