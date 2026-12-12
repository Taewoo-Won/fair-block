# Fair Block

**Evidence-priced OTC for long-tail Solana tokens.** Selling $100k of a thin token into the pools can lose 5–90% to price impact, so big trades move off-exchange — where the price is whatever two people type in. Fair Block measures a *fair band* for the block from live market data and settles the agreed trade in **one Solana transaction that both wallets must sign**: the token and the USDC move together or not at all.

Track: Trading & Financial Markets.

## What it does
1. **Fair band.** Enter a mint and a block size. Fair Block reads the token's CoinGecko on-chain price, then asks Jupiter what the pools would *pay* for that exact quantity (ExactIn sell) and what they would *charge* for it (ExactOut buy). Any price inside `[pool bid, pool ask]` leaves both sides better off than the pools; the app shows by how much.
2. **Deal.** Seller, buyer, quantity and agreed price are stored with the band and its timestamp, so either side can later show why the price was fair.
3. **Atomic settlement.** The server builds one transaction — token seller→buyer, USDC buyer→seller, missing token accounts created idempotently — and simulates it on mainnet before anyone signs. Each wallet signs the same bytes (Wallet Standard `solana:signTransaction`); when both signatures are in, it is sent.

Measured 2026-12-04 02:23 KST (2026-12-03 17:23 UTC) with live Jupiter quotes, $100k blocks — `fairband_run_1204.jsonl` (last four lines):

| token | band width (of CoinGecko price) | each side saves vs the pools at mid-band | buy-side quote |
|---|---|---|---|
| STONK | 9.6% | $4,806 | same quantity (ExactOut) |
| CLAUDIA | 53.8% | $26.9k | same dollar size* |
| SI | 52.5% | $26.2k | same dollar size* |
| JOB | 120.7% | $60.4k | same dollar size* |

\* Jupiter returns no ExactOut route for these pools, so the buy side is quoted for the same USD size instead of the same token quantity; the app says which mode it used. Quotes move minute to minute.

## Screenshots
Live data, captured 2026-12-04 KST (STONK, $100k block).

| 1 · Measure | 2 · Agree | 3 · Sign & settle |
|---|---|---|
| ![fair band](docs/01_band.png) | ![agree a price](docs/02_agree.png) | ![settlement](docs/03_settle.png) |

1. The pools would pay 0.05893 and charge 0.06566 per token for this block; CoinGecko's price sits inside the band.
2. Dragging the agreed price splits the savings between the two sides live.
3. A 300-token deal between two real mainnet wallets: the settlement transaction passes a mainnet simulation (18,064 compute units) before anyone signs.

## Live demo
**https://taewoo-won.github.io/fair-block/** — the same page as a static site (GitHub Pages, `.github/workflows/pages.yml`). With no server, the browser does every step itself (`web/fairblock.js`): CoinGecko on-chain API (public GeckoTerminal endpoints), Jupiter quotes and a public Solana RPC (PublicNode — `api.mainnet-beta.solana.com` refuses browser origins; override with `?rpc=<url>`). The deal and the collected signatures travel inside the link (`#d=…`): after you sign, send the page link to the other side. `tests/test_js_parity.py` checks that the browser builds byte-for-byte the same transactions as `soltx.py`.

## Run it
Python 3.10+ only — no packages to install.
```bash
cp .env.example .env   # optional; export the variables you set
python3 server.py      # http://localhost:8787
python3 -m unittest discover -s tests   # browser-parity tests need Playwright, otherwise skipped
```
A browser Solana wallet (Phantom, Solflare, Backpack — any Wallet Standard wallet) is needed only for the signing step.

Check settlement without any keys (mainnet simulation, signature check off):
```bash
python3 sim_check.py <mint> <seller wallet> <buyer wallet> <token qty> <usdc>
```

## How CoinGecko API is used
- `GET /onchain/networks/solana/tokens/{mint}` — symbol, decimals and the USD reference price drawn on the band (`exitprice.token_info`).
- `GET /onchain/networks/solana/tokens/{mint}/pools` — pool list and reserves; `errtable.py` compares a constant-product impact model built from them with Jupiter quotes (research behind the band, `errtable_run.json`).
- With `COINGECKO_API_KEY` the Pro on-chain endpoints are used (`pro-api.coingecko.com/api/v3/onchain`); without it, the public GeckoTerminal API. The key stays on the server.

## How Solana is used
- Reads mint program and decimals (`getAccountInfo`), derives associated token accounts (PDA, implemented in `soltx.py`), and simulates the settlement (`simulateTransaction`).
- Builds a two-signer transaction with SPL Token `TransferChecked` legs and `CreateIdempotent` associated-token-account instructions — atomicity comes from the runtime, no custom program or escrow.
- Optional durable nonce: `CreateAccount` + `InitializeNonceAccount` (the server signs only the fresh nonce key and discards it), then `AdvanceNonceAccount` as the first settlement instruction.
- Collects both wallet signatures through the Wallet Standard and submits with `sendTransaction`.

## Limits
- By default the transaction uses a recent blockhash, so both signatures must arrive within about a minute. The buyer can instead turn on a **durable nonce** (one-off nonce account, ~0.001 SOL rent, buyer is the authority): the settlement then starts with `AdvanceNonceAccount` and the signatures do not expire, so the two sides can sign hours apart.
- Bands are quotes at one moment; the app shows when they were measured. Not financial advice.

## Data attribution
Price and pool data provided by [CoinGecko](https://www.coingecko.com) (GeckoTerminal on-chain API). Swap quotes by Jupiter.
