# Rental payout leakage: model output

Claims simulated per scenario: 10,000. Seed: 42. All figures are model estimates driven by the inputs in `config/assumptions.json`.

| Metric | Industry baseline | Due diligence done | No due diligence |
|---|---:|---:|---:|
| Mean rental days | 15.1 | 13.0 | 18.6 |
| 90th percentile rental days | 22.3 | 19.8 | 26.9 |
| Insurer-controllable days (per claim) | 2.95 | 0.92 | 6.48 |
| Controllable share of rental days | 19.6% | 7.1% | 34.9% |
| Avg first-party payout (per first-party claim) | $598 | $519 | $735 |
| Avg third-party loss-of-use payout (per third-party claim) | $936 | $765 | $1,214 |
| Avg insurer outflow (per rental claim, all channels) | $697 | $591 | $875 |
| Avg customer gap (per first-party claim) | $332 | $244 | $475 |
| Adjuster hours per claim | 1.27 | 1.45 | 2.29 |
| Adjuster cost per claim | $57 | $65 | $103 |
| Total cost per claim (outflow + adjuster) | $754 | $656 | $978 |
| Total cost per 10,000 claims | $7,539,095 | $6,561,271 | $9,776,445 |
| Adjuster FTE-equivalent per 10,000 claims | 7.96 | 9.05 | 14.30 |

## Due diligence economics

- Doing due diligence instead of the current baseline saves about $98 per rental claim, or $977,824 per 10,000 claims, after adjuster cost.
- Skipping due diligence costs about $322 more per rental claim than doing it, or $3,215,174 per 10,000 claims.

## Sensitivity: cost of skipping due diligence (per rental claim)

Each input is moved alone, holding the rest at base values. Sorted by swing.

| Input | Low value | High value | Cost at low | Cost at high | Swing |
|---|---:|---:|---:|---:|---:|
| First-party share of rentals (low = more third-party) | 0.5 | 0.9 | $365 | $274 | $90 |
| No-DD post-ready drift probability | 0.5 | 0.9 | $266 | $338 | $72 |
| No-DD extension-without-authorization probability | 0.1 | 0.4 | $286 | $354 | $68 |
| First-party daily limit (USD) | 30 | 50 | $281 | $345 | $64 |
| Market rate multiplier | 0.8 | 1.2 | $297 | $345 | $48 |
| Controlled reconciliation probability | 0.04 | 0.15 | $327 | $305 | $22 |
| Adjuster loaded hourly cost (USD) | 35 | 60 | $311 | $332 | $21 |
| Total-loss share of rentals | 0.1 | 0.25 | $316 | $323 | $7 |
| Repair-time spread (CV) | 0.25 | 0.5 | $321 | $315 | $6 |

