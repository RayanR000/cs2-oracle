# Site redesign: price history, pictures, market table

**2026-12-27.** The home page was a search box on an empty screen and an item page was a table. The new layout
follows two references: Pricempire's market table (home) and TipRanks' forecast page (item chart).

- Home: a sortable table, most expensive first, with price-group tabs. Search moved to the header.
- Item: 90 days of price with the 80% range fanning out 14 days ahead (7 and 30 on a toggle). The 95% range is in
  the table.
- Accuracy: restyled only. No number changed.
- Ratings stay off (`RATINGS_PUBLIC`).

What the export now publishes, which the public repo did not before:

- **90 days of daily price per item**: the forecaster's vote, then its 3-day anchor median, so the line ends at
  `current_price`. The data repo itself stays private. The 2026-12-16 spec listed cross-source price-history
  charts as a non-goal; this is one consensus line.
- Item pictures from [CSGO-API](https://github.com/ByMykel/CSGO-API), hotlinked from Steam's CDN and fetched at
  build time. A failed fetch publishes the site without them.

`site.yml` now checks out `price-archive/prices-*.parquet` as well as the ops partitions. A missing price
archive fails the export, so the previous site stays up.

Second pass, more references: wear/StatTrak switcher (CSGOSkins.gg); two-column item page, 90-day range bar,
watchlist and `/` to search (CoinGecko); shaded chart with a cursor tooltip and 1/3-month history (Google
Finance); category filters (CSMarketCap). The watchlist lives in the browser's local storage; nothing is sent
anywhere.

Third pass, look: in-game rarity colours behind every skin (the export now publishes each item's `color`), amber
for forecasts and controls, Barlow Semi Condensed headings, and a home showcase of the dearest forecast item in
three categories.
