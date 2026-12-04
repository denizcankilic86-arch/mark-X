# Mark X - the simple version

After all the experiments, I deleted most of the code. This version has **one strategy**: a daily trend breakout.

## What I was trying to do in this version
- **Entry (long):** close above the previous 20-day high, price above the 100 EMA, ADX above 20, and BTC trend pointing up. Short is the mirror image.
- **Exit:** initial stop at 2.5 x ATR, then a trailing stop at 4 x ATR. Stop moves to break-even after +1.5R.
- **Risk:** 0.15% of the balance per trade, caps on total open risk and on same-direction risk (10 coins behave like one BTC bet), a drawdown brake, and a market-regime filter (BTC 4h ADX).
- **Performance tracker:** adjusts risk from net R history; never touches the strategy parameters.
- **Tools to stay honest:** `arastirma.py` (fast research simulator), `optimize_et.py` (walk-forward), `uzun_donem_dogrulama.py` (multi-year check with monthly t-stat).
- The live bot, the backtest and the research code all call the same signal function.

## What I measured along the way (net of fees and slippage)
| Approach | Net result |
|---|---|
| 1-minute classic indicators | -0.22R per trade |
| 15m / 1h / 4h breakouts | ~0R |
| Portfolio mean reversion | negative |
| ICT sweep (1h) | -0.30R, -86% balance |
| **Daily trend breakout (this version)** | **~+0.13R, ~73 trades over 2 years** |

## What I got wrong (and learned)
- **Selecting the "strongest" signals had no evidence behind it.** I used to take only the top 3 of 10 correlated signals at 0.5% risk (57 trades, -0.21R, -4.4%). Splitting the same total risk across *all* signals at 0.15% each did better (73 trades, +0.13R, +1.6%, max drawdown 1.0%).
- **73 trades is a tiny sample**, and most of them were the same BTC-driven bet on different coins. The result is statistically weak, so it still needs longer validation before I'd trust it.
- Less code made every mistake easier to see.

## Run
```bash
python backtest/uzun_donem_dogrulama.py   # download daily data and validate
python core/engine.py                     # paper bot (TEST_MODE, no real orders)
```