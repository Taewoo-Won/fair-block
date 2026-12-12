// Fair Block in the browser — the same logic as fairband.py + soltx.py + server.py, with no server.
// Used by the hosted static page (GitHub Pages): public CoinGecko on-chain (GeckoTerminal) API,
// Jupiter quotes and a public Solana RPC are all CORS-open, and the deal lives in the link itself.
// No API key is used here (keys belong on the server only).
'use strict';
const FB = (() => {
  const B58 = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz';
  const TOKEN = 'TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA';
  const ATA = 'ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL';
  const SYSTEM = '11111111111111111111111111111111';
  const SYSVAR_RECENT = 'SysvarRecentB1ockHashes11111111111111111111';
  const SYSVAR_RENT = 'SysvarRent111111111111111111111111111111111';
  const USDC = 'EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v';
  const NONCE_SPACE = 80;
  // api.mainnet-beta.solana.com answers 403 to browser origins (checked 2026-12-04), so the static
  // page uses PublicNode's free CORS-open endpoint; ?rpc=<url> overrides it.
  const cfg = {rpc: (typeof location !== 'undefined' && new URLSearchParams(location.search).get('rpc')) || 'https://solana-rpc.publicnode.com', cg: 'https://api.geckoterminal.com/api/v2',
               jup: 'https://lite-api.jup.ag/swap/v1/quote'};

  // ---- bytes ----
  const cat = (...a) => { const n = a.reduce((s, x) => s + x.length, 0), o = new Uint8Array(n); let i = 0;
    for (const x of a) { o.set(x, i); i += x.length; } return o; };
  const b64 = u => btoa(String.fromCharCode(...u));
  const unb64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
  function b58d(s) { let n = 0n; for (const c of s) { const v = B58.indexOf(c); if (v < 0) throw new Error('bad base58'); n = n * 58n + BigInt(v); }
    const bytes = []; while (n > 0n) { bytes.unshift(Number(n & 255n)); n >>= 8n; }
    let z = 0; while (s[z] === '1') z++; return Uint8Array.from([...new Array(z).fill(0), ...bytes]); }
  function b58e(b) { let n = 0n; for (const x of b) n = n * 256n + BigInt(x); let s = '';
    while (n > 0n) { s = B58[Number(n % 58n)] + s; n /= 58n; } let z = 0; while (b[z] === 0) z++; return '1'.repeat(z) + s; }
  function pk(s) { const b = b58d(s); if (b.length !== 32) throw new Error('bad address ' + s); return b; }
  const u8 = n => Uint8Array.of(n);
  function u32(n) { const o = new Uint8Array(4); new DataView(o.buffer).setUint32(0, n, true); return o; }
  function u64(n) { const o = new Uint8Array(8); new DataView(o.buffer).setBigUint64(0, BigInt(n), true); return o; }
  function cu16(n) { const o = []; for (;;) { const b = n & 0x7f; n >>= 7; if (n) o.push(b | 0x80); else { o.push(b); return Uint8Array.from(o); } } }

  // ---- ed25519 on-curve check for program-derived addresses ----
  const P = 2n ** 255n - 19n;
  const pw = (b, e) => { let r = 1n; b %= P; while (e > 0n) { if (e & 1n) r = r * b % P; b = b * b % P; e >>= 1n; } return r; };
  const D = ((-121665n * pw(121666n, P - 2n)) % P + P) % P;
  function onCurve(h) { let y = 0n; for (let i = 31; i >= 0; i--) y = (y << 8n) | BigInt(h[i]); y &= (1n << 255n) - 1n;
    if (y >= P) return false; const y2 = y * y % P; const x2 = ((y2 - 1n + P) % P) * pw((D * y2 + 1n) % P, P - 2n) % P;
    if (x2 === 0n) return true; return pw(x2, (P - 1n) / 2n) === 1n; }
  const sha = async b => new Uint8Array(await crypto.subtle.digest('SHA-256', b));
  async function findPda(seeds, program) {
    for (let bump = 255; bump >= 0; bump--) {
      const h = await sha(cat(...seeds, u8(bump), pk(program), new TextEncoder().encode('ProgramDerivedAddress')));
      if (!onCurve(h)) return b58e(h);
    } throw new Error('no PDA'); }
  const ata = (owner, mint, prog = TOKEN) => findPda([pk(owner), pk(prog), pk(mint)], ATA);

  // ---- message / instructions ----
  function compileMessage(payer, ixs, blockhash) {
    const meta = new Map([[payer, [true, true]]]), order = [payer];
    for (const [prog, accs] of ixs) { for (const [a, s, w] of accs) { if (!meta.has(a)) { meta.set(a, [false, false]); order.push(a); }
      const m = meta.get(a); m[0] = m[0] || s; m[1] = m[1] || w; }
      if (!meta.has(prog)) { meta.set(prog, [false, false]); order.push(prog); } }
    const g = [[true, true], [true, false], [false, true], [false, false]].map(([s, w]) => order.filter(a => meta.get(a)[0] === s && meta.get(a)[1] === w));
    const keys = g.flat(), idx = new Map(keys.map((k, i) => [k, i]));
    const parts = [Uint8Array.of(g[0].length + g[1].length, g[1].length, g[3].length), cu16(keys.length), ...keys.map(pk), pk(blockhash), cu16(ixs.length)];
    for (const [prog, accs, data] of ixs) parts.push(u8(idx.get(prog)), cu16(accs.length), Uint8Array.from(accs.map(([a]) => idx.get(a))), cu16(data.length), data);
    return {msg: cat(...parts), signers: [...g[0], ...g[1]]}; }
  const unsignedTx = (msg, n) => cat(cu16(n), new Uint8Array(64 * n), msg);
  const transferChecked = (src, mint, dst, owner, amount, dec, prog) =>
    [prog, [[src, false, true], [mint, false, false], [dst, false, true], [owner, true, false]], cat(u8(12), u64(amount), u8(dec))];
  const createAtaIdem = async (payer, owner, mint, prog) =>
    [ATA, [[payer, true, true], [await ata(owner, mint, prog), false, true], [owner, false, false], [mint, false, false], [SYSTEM, false, false], [prog, false, false]], u8(1)];
  const advanceNonceIx = (nonce, auth) => [SYSTEM, [[nonce, false, true], [SYSVAR_RECENT, false, false], [auth, true, false]], u32(4)];
  const createNonceIxs = (payer, nonce, auth, lamports) => [
    [SYSTEM, [[payer, true, true], [nonce, true, true]], cat(u32(0), u64(lamports), u64(NONCE_SPACE), pk(SYSTEM))],
    [SYSTEM, [[nonce, false, true], [SYSVAR_RECENT, false, false], [SYSVAR_RENT, false, false]], cat(u32(6), pk(auth))]];
  async function blockTrade(seller, buyer, mint, qtyRaw, dec, mintProg, usdcRaw, usdc, blockhash, nonce) {
    const ixs = [...(nonce ? [advanceNonceIx(nonce, buyer)] : []), await createAtaIdem(buyer, buyer, mint, mintProg),
      await createAtaIdem(buyer, seller, usdc, TOKEN),
      transferChecked(await ata(seller, mint, mintProg), mint, await ata(buyer, mint, mintProg), seller, qtyRaw, dec, mintProg),
      transferChecked(await ata(buyer, usdc, TOKEN), usdc, await ata(seller, usdc, TOKEN), buyer, usdcRaw, 6, TOKEN)];
    const {msg, signers} = compileMessage(buyer, ixs, blockhash);
    return {tx_b64: b64(unsignedTx(msg, signers.length)), message_b64: b64(msg), signers}; }

  // ---- network ----
  async function getJSON(url, tries = 3) { for (let i = 0; ; i++) { const r = await fetch(url, {headers: {Accept: 'application/json'}});
    if (r.status === 429 && i < tries - 1) { await new Promise(s => setTimeout(s, 3000 + 5000 * i)); continue; }
    const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error((j.error || j.errors?.[0]?.title || 'HTTP ' + r.status) + ' — ' + url.split('?')[0]); return j; } }
  async function rpc(method, params) { const r = await fetch(cfg.rpc, {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({jsonrpc: '2.0', id: 1, method, params})}); const j = await r.json(); if (j.error) throw new Error(j.error.message || JSON.stringify(j.error)); return j.result; }
  async function mintMeta(mint) { const v = (await rpc('getAccountInfo', [mint, {encoding: 'jsonParsed'}])).value; return [v.owner, +v.data.parsed.info.decimals]; }
  async function nonceValue(n) { return (await rpc('getAccountInfo', [n, {encoding: 'jsonParsed'}])).value.data.parsed.info.blockhash; }
  async function tokenInfo(mint) { const a = (await getJSON(`${cfg.cg}/networks/solana/tokens/${mint}`)).data.attributes;
    return {symbol: a.symbol, decimals: +a.decimals, price_usd: +(a.price_usd || 0)}; }
  const quote = p => getJSON(cfg.jup + '?' + new URLSearchParams({slippageBps: '5000', ...p}));

  async function band(mint, sizeUsd) {        // fairband.band
    const info = await tokenInfo(mint), mark = info.price_usd, dec = info.decimals;
    if (!(mark > 0)) throw new Error('CoinGecko has no USD price for this token');
    const qtyRaw = BigInt(Math.floor(sizeUsd / mark * 10 ** dec)), qty = Number(qtyRaw) / 10 ** dec;
    const s = await quote({inputMint: mint, outputMint: USDC, amount: String(qtyRaw)});
    const sellUsd = +s.outAmount / 1e6, sellImp = +(s.priceImpactPct || 0);
    await new Promise(r => setTimeout(r, 1200));
    let buyPx, buyImp, buyMode;
    try { const b = await quote({inputMint: USDC, outputMint: mint, amount: String(qtyRaw), swapMode: 'ExactOut'});
      buyPx = (+b.inAmount / 1e6) / qty; buyImp = +(b.priceImpactPct || 0); buyMode = 'exact_out'; }
    catch (e) { const b = await quote({inputMint: USDC, outputMint: mint, amount: String(Math.floor(sizeUsd * 1e6))});
      buyPx = sizeUsd / (+b.outAmount / 10 ** dec); buyImp = +(b.priceImpactPct || 0); buyMode = 'exact_in_usd'; }
    const sellPx = sellUsd / qty, otc = (sellPx + buyPx) / 2;
    return {mint, symbol: info.symbol, size_usd: sizeUsd, mark_usd: mark, sell_px: sellPx, buy_px: buyPx,
      band_width_pct: Math.round(10000 * (buyPx - sellPx) / mark) / 100, mark_in_band: sellPx <= mark && mark <= buyPx, otc_px: otc,
      seller_saves_usd: Math.round((otc - sellPx) * qty * 100) / 100, buyer_saves_usd: Math.round((buyPx - otc) * qty * 100) / 100,
      jup_impact_pct: {sell: sellImp, buy: buyImp}, buy_mode: buyMode, decimals: dec, measured_at: Math.floor(Date.now() / 1000)}; }

  // ---- deal (lives in the link: #d=<base64 JSON>) ----
  const ADDR = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;
  async function createDeal(body) {
    for (const a of [body.mint, body.seller, body.buyer]) if (!ADDR.test(a)) throw new Error('bad address');
    const qty = +body.qty, price = +body.price_usd, b = body.band;
    const id = [...crypto.getRandomValues(new Uint8Array(5))].map(x => x.toString(16).padStart(2, '0')).join('');
    return {id, created: Math.floor(Date.now() / 1000), mint: body.mint, symbol: b.symbol, seller: body.seller, buyer: body.buyer,
      qty, price_usd: price, usdc: Math.round(qty * price * 1e6) / 1e6, band: b, in_band: b.sell_px <= price && price <= b.buy_px,
      seller_saves_usd: Math.round((price - b.sell_px) * qty * 100) / 100, buyer_saves_usd: Math.round((b.buy_px - price) * qty * 100) / 100,
      status: 'open', events: []}; }

  async function hasAccount(a) { return (await rpc('getAccountInfo', [a, {encoding: 'base64'}])).value !== null; }
  async function explain(err, d, hasNonce, prog, has = hasAccount) {   // server.explain
    if (!err) return 'both legs would succeed';
    if (err === 'AccountNotFound') return 'buyer wallet has no SOL on this network to pay the fee — nothing would move';
    const ie = err.InstructionError; if (!ie) return 'simulation failed: ' + JSON.stringify(err);
    const [idx, code] = ie, leg = idx - (hasNonce ? 1 : 0);
    if (leg === 2 || leg === 3) {
      const [who, owner, mint, amt, sym, p] = leg === 2 ? ['seller', d.seller, d.mint, d.qty.toLocaleString(), d.symbol, prog || TOKEN]
                                                       : ['buyer', d.buyer, USDC, d.usdc.toLocaleString(), 'USDC', TOKEN];
      let exists = null; try { exists = await has(await ata(owner, mint, p)); } catch (e) {}
      if (exists === false) return `${who} has no ${sym} token account (holds none) — nothing would move`;
      if (JSON.stringify(code) === '{"Custom":1}' || exists) return `${who} does not hold ${amt} ${sym} — nothing would move`;
    }
    return `instruction ${idx} failed: ${JSON.stringify(code)}`; }

  async function buildTx(d) {
    const [prog, dec] = await mintMeta(d.mint);
    const nonce = d.nonce_tx && d.nonce_tx.signature ? d.nonce_tx.address : null;
    const bh = nonce ? await nonceValue(nonce) : (await rpc('getLatestBlockhash', [])).value.blockhash;
    const t = await blockTrade(d.seller, d.buyer, d.mint, BigInt(Math.round(d.qty * 10 ** dec)), dec, prog, BigInt(Math.round(d.usdc * 1e6)), USDC, bh, nonce);
    t.durable_nonce = nonce;
    const sim = (await rpc('simulateTransaction', [t.tx_b64, {encoding: 'base64', sigVerify: false}])).value;
    t.simulation = {err: sim.err, units: sim.unitsConsumed, why: await explain(sim.err, d, !!nonce, prog)};
    d.tx = t; d.status = 'signing'; d.events.push({t: Math.floor(Date.now() / 1000), e: 'tx built', sim_err: sim.err}); return d; }

  async function buildNonce(d) {   // one-off nonce key made and used here, never stored
    const k = await crypto.subtle.generateKey({name: 'Ed25519'}, true, ['sign', 'verify']);
    const addr = b58e(new Uint8Array(await crypto.subtle.exportKey('raw', k.publicKey)));
    const lam = await rpc('getMinimumBalanceForRentExemption', [NONCE_SPACE]);
    const bh = (await rpc('getLatestBlockhash', [])).value.blockhash;
    const {msg, signers} = compileMessage(d.buyer, createNonceIxs(d.buyer, addr, d.buyer, lam), bh);
    const tx = unsignedTx(msg, signers.length), i = signers.indexOf(addr), h = cu16(signers.length).length;
    tx.set(new Uint8Array(await crypto.subtle.sign('Ed25519', k.privateKey, msg)), h + 64 * i);
    d.nonce_tx = {tx_b64: b64(tx), signers, address: addr, rent_lamports: lam};
    d.events.push({t: Math.floor(Date.now() / 1000), e: 'nonce tx built', nonce: addr}); return d; }

  async function addSigned(d, signedB64, which = 'tx') {   // server.add_signed
    const t = d[which], mine = unb64(t.tx_b64), got = unb64(signedB64), n = mine[0], h = 1 + 64 * n;
    if (got.length !== mine.length || got.slice(h).some((x, i) => x !== mine[h + i])) throw new Error('wallet changed the transaction');
    for (let i = 0; i < n; i++) { const s = got.slice(1 + 64 * i, 65 + 64 * i); if (s.some(x => x)) mine.set(s, 1 + 64 * i); }
    t.tx_b64 = b64(mine);
    t.signed_by = t.signers.filter((_, i) => mine.slice(1 + 64 * i, 65 + 64 * i).some(x => x));
    if (t.signed_by.length === n) { const sig = await rpc('sendTransaction', [t.tx_b64, {encoding: 'base64'}]); t.signature = sig;
      if (which === 'tx') { d.status = 'sent'; d.signature = sig; } d.events.push({t: Math.floor(Date.now() / 1000), e: which + ' sent', sig}); }
    return d; }

  const toLink = d => '#d=' + btoa(unescape(encodeURIComponent(JSON.stringify(d)))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const fromLink = h => { const m = /#d=([\w-]+)/.exec(h); if (!m) return null; const s = m[1].replace(/-/g, '+').replace(/_/g, '/');
    return JSON.parse(decodeURIComponent(escape(atob(s + '='.repeat((4 - s.length % 4) % 4))))); };

  return {cfg, b58e, b58d, ata, findPda, onCurve, compileMessage, blockTrade, createNonceIxs, band, tokenInfo, createDeal, buildTx,
          buildNonce, addSigned, explain, toLink, fromLink, b64, unb64, USDC, TOKEN};
})();
if (typeof module !== 'undefined') module.exports = FB;
