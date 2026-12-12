"""Minimal Solana transaction builder for Fair Block (standard library + hashlib only).

Builds ONE legacy transaction that moves the token seller->buyer and USDC buyer->seller.
Both wallets are required signers, so neither leg can land without the other (atomic).
Fee payer = buyer. Destination token accounts are created idempotently if missing.
"""
import base64, hashlib, json, os, struct, urllib.request

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
TOKEN = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN22 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
ATA = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
SYSTEM = "11111111111111111111111111111111"
SYSVAR_RECENT = "SysvarRecentB1ockHashes11111111111111111111"
SYSVAR_RENT = "SysvarRent111111111111111111111111111111111"
NONCE_SPACE = 80
RPC = os.environ.get("SOLANA_RPC", "https://api.mainnet-beta.solana.com")


def b58d(s):
    n = 0
    for c in s:
        n = n * 58 + B58.index(c)
    b = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return b"\0" * (len(s) - len(s.lstrip("1"))) + b


def b58e(b):
    n = int.from_bytes(b, "big"); s = ""
    while n:
        n, r = divmod(n, 58); s = B58[r] + s
    return "1" * (len(b) - len(b.lstrip(b"\0"))) + s


def pk(s):
    b = b58d(s)
    if len(b) != 32:
        raise ValueError(f"bad pubkey {s}")
    return b


# --- ed25519 on-curve check (for program-derived addresses) ---
P = 2 ** 255 - 19
D = (-121665 * pow(121666, P - 2, P)) % P


def on_curve(b):
    y = int.from_bytes(b, "little") & ((1 << 255) - 1)
    if y >= P:
        return False
    y2 = y * y % P
    x2 = (y2 - 1) * pow(D * y2 + 1, P - 2, P) % P
    if x2 == 0:
        return True
    return pow(x2, (P - 1) // 2, P) == 1


def find_pda(seeds, program):
    for bump in range(255, -1, -1):
        h = hashlib.sha256(b"".join(seeds) + bytes([bump]) + pk(program) + b"ProgramDerivedAddress").digest()
        if not on_curve(h):
            return b58e(h), bump
    raise ValueError("no PDA")


def ata(owner, mint, token_program=TOKEN):
    return find_pda([pk(owner), pk(token_program), pk(mint)], ATA)[0]


def cu16(n):
    out = b""
    while True:
        b = n & 0x7F; n >>= 7
        if n:
            out += bytes([b | 0x80])
        else:
            return out + bytes([b])


def compile_message(payer, ixs, blockhash):
    """ixs: [(program, [(pubkey, is_signer, is_writable)], data)] -> message bytes, signer list."""
    meta = {payer: [True, True]}
    order = [payer]
    for prog, accs, _ in ixs:
        for a, s, w in accs:
            if a not in meta:
                meta[a] = [False, False]; order.append(a)
            meta[a][0] |= s; meta[a][1] |= w
        if prog not in meta:
            meta[prog] = [False, False]; order.append(prog)
    groups = [[a for a in order if meta[a] == g] for g in ([True, True], [True, False], [False, True], [False, False])]
    keys = sum(groups, [])
    idx = {a: i for i, a in enumerate(keys)}
    msg = bytes([len(groups[0]) + len(groups[1]), len(groups[1]), len(groups[3])])
    msg += cu16(len(keys)) + b"".join(pk(k) for k in keys) + pk(blockhash) + cu16(len(ixs))
    for prog, accs, data in ixs:
        msg += bytes([idx[prog]]) + cu16(len(accs)) + bytes(idx[a] for a, _, _ in accs) + cu16(len(data)) + data
    return msg, groups[0] + groups[1]


def transfer_checked(src, mint, dst, owner, amount, decimals, prog):
    return (prog, [(src, False, True), (mint, False, False), (dst, False, True), (owner, True, False)],
            bytes([12]) + struct.pack("<Q", amount) + bytes([decimals]))


def create_ata_idem(payer, owner, mint, prog):
    return (ATA, [(payer, True, True), (ata(owner, mint, prog), False, True), (owner, False, False),
                  (mint, False, False), (SYSTEM, False, False), (prog, False, False)], bytes([1]))


def advance_nonce_ix(nonce, authority):
    return (SYSTEM, [(nonce, False, True), (SYSVAR_RECENT, False, False), (authority, True, False)],
            struct.pack("<I", 4))


def create_nonce_ixs(payer, nonce, authority, lamports):
    """System CreateAccount (nonce keypair signs) + InitializeNonceAccount(authority)."""
    return [(SYSTEM, [(payer, True, True), (nonce, True, True)],
             struct.pack("<IQQ", 0, lamports, NONCE_SPACE) + pk(SYSTEM)),
            (SYSTEM, [(nonce, False, True), (SYSVAR_RECENT, False, False), (SYSVAR_RENT, False, False)],
             struct.pack("<I", 6) + pk(authority))]


def create_mint_ixs(payer, mint, decimals, authority, lamports):
    """CreateAccount(82 bytes, owner Token) + InitializeMint2 — for devnet test tokens."""
    return [(SYSTEM, [(payer, True, True), (mint, True, True)], struct.pack("<IQQ", 0, lamports, 82) + pk(TOKEN)),
            (TOKEN, [(mint, False, True)], bytes([20, decimals]) + pk(authority) + bytes([0]))]


def mint_to_ix(mint, dest, authority, amount):
    return (TOKEN, [(mint, False, True), (dest, False, True), (authority, True, False)],
            bytes([7]) + struct.pack("<Q", amount))


def nonce_value(nonce):
    """Current durable-nonce value (used in place of a recent blockhash)."""
    v = rpc("getAccountInfo", [nonce, {"encoding": "jsonParsed"}])["value"]
    return v["data"]["parsed"]["info"]["blockhash"]


def block_trade(seller, buyer, mint, qty_raw, dec, mint_prog, usdc_raw, usdc, blockhash, nonce=None):
    """Unsigned atomic swap: token qty seller->buyer, USDC buyer->seller. Buyer pays fees.
    With nonce (a durable-nonce account whose authority is the buyer), `blockhash` must be the
    nonce value and the signatures do not expire after ~60 s."""
    ixs = ([advance_nonce_ix(nonce, buyer)] if nonce else []) + [create_ata_idem(buyer, buyer, mint, mint_prog),
           create_ata_idem(buyer, seller, usdc, TOKEN),
           transfer_checked(ata(seller, mint, mint_prog), mint, ata(buyer, mint, mint_prog), seller, qty_raw, dec, mint_prog),
           transfer_checked(ata(buyer, usdc, TOKEN), usdc, ata(seller, usdc, TOKEN), buyer, usdc_raw, 6, TOKEN)]
    msg, signers = compile_message(buyer, ixs, blockhash)
    tx = cu16(len(signers)) + b"\0" * 64 * len(signers) + msg
    return {"tx_b64": base64.b64encode(tx).decode(), "message_b64": base64.b64encode(msg).decode(),
            "signers": signers}


def sign_into(tx_b64, signer, secret32):
    """Put one ed25519 signature (from a 32-byte seed) into its slot of a serialized tx."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    tx = bytearray(base64.b64decode(tx_b64)); n = tx[0]; msg = bytes(tx[1 + 64 * n:])
    keys = [b58e(msg[4 + 32 * i: 36 + 32 * i]) for i in range(n)]
    i = keys.index(signer)
    tx[1 + 64 * i: 65 + 64 * i] = Ed25519PrivateKey.from_private_bytes(secret32).sign(msg)
    return base64.b64encode(bytes(tx)).decode()


def rpc(method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(RPC, body, {"Content-Type": "application/json", "User-Agent": "fair-block/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        out = json.load(r)
    if "error" in out:
        raise RuntimeError(out["error"])
    return out["result"]


def mint_meta(mint):
    """(token program id, decimals) read from chain."""
    v = rpc("getAccountInfo", [mint, {"encoding": "jsonParsed"}])["value"]
    return v["owner"], int(v["data"]["parsed"]["info"]["decimals"])
