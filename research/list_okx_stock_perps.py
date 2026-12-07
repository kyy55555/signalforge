import ccxt

okx = ccxt.okx()
markets = okx.load_markets()

swaps = [s for s, m in markets.items() if m["swap"] and m["quote"] == "USDT"]
tickers = okx.fetch_tickers(swaps)

rows = []
for s in swaps:
    m = markets[s]
    t = tickers.get(s)
    if not t or t["last"] is None or t["baseVolume"] is None:
        continue
    cat = m["info"].get("instCategory")
    vol = t["last"] * t["baseVolume"] * m["contractSize"] / 1_000_000
    rows.append((cat, s.split("/")[0], vol))

for cat in sorted(set(r[0] for r in rows), key=str):
    group = sorted([r for r in rows if r[0] == cat], key=lambda r: r[2], reverse=True)
    print(f"\n=== instCategory = {cat}（共 {len(group)} 个）===")
    for i, (_, coin, vol) in enumerate(group[:30], start=1):
        print(f"{i:2}. {coin:12} {vol:,.1f}M")