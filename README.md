# Rental Payout Leakage Model

A reproducible model of what rental reimbursement and third-party loss-of-use payouts cost an auto insurer, and how much of that cost comes from rental days the insurer could have controlled.

The question it answers: **when due diligence is skipped on a rental, how much does the insurer pay out, and what does that do to adjuster workload and the claim bottleneck?**

## Bottom line

Results from the default run (`--claims 10000 --seed 42`). All figures are model estimates. See the caveats below before quoting them.

| Metric (per rental claim unless noted) | Industry baseline | Due diligence done | No due diligence |
|---|---:|---:|---:|
| Mean rental days | 15.1 | 13.0 | 18.6 |
| Insurer-controllable days | 2.95 | 0.92 | 6.48 |
| Controllable share of rental days | 19.6% | 7.1% | 34.9% |
| Avg insurer outflow | $697 | $591 | $875 |
| Avg customer gap (first-party claims) | $332 | $244 | $475 |
| Adjuster hours | 1.27 | 1.45 | 2.29 |
| Total cost (outflow + adjuster) | $754 | $656 | $978 |
| Total cost per 10,000 claims | $7.54M | $6.56M | $9.78M |

What the model says:

- **Skipping due diligence costs about $322 more per rental claim** than doing it, or about $3.2M per 10,000 claims in this run.
- **The cap protects against the daily rate, not against duration.** Under no due diligence, first-party payouts rise about 23% over the baseline even though the daily limit is unchanged. Days drive the cost.
- **Third-party loss-of-use is where due diligence matters most.** That channel has no daily cap, so every extra day is paid at the full market rate.
- **Due diligence costs more adjuster time, not less.** Checkpoints and up-front verification add about 0.18 hours per claim, and the payout savings are much larger than that.
- **The bottleneck is insurer-side waiting.** The controllable days come from inspection waits, reconciliation, post-ready drift, unauthorized extensions, and total-loss settlement lag. Repair time itself is held constant across scenarios.

## How to run

Python 3.8 or newer. Standard library only, no install step.

```bash
python3 src/rental_payout_model.py                 # default run, writes outputs/
python3 src/rental_payout_model.py --claims 50000  # larger simulation
python3 src/rental_payout_model.py --no-sensitivity
python3 -m unittest discover -s tests -v           # 8 checks
```

The default run takes under a second.

## Repository layout

```
config/assumptions.json     every input, tagged as sourced or assumption, with citations
src/rental_payout_model.py  simulation, scenarios, sensitivity, output writers
tests/test_model.py         validation checks (mix math, caps, expected values, reproducibility)
outputs/summary.md          the tables above, regenerated on each run
outputs/scenario_summary.csv
outputs/sensitivity.csv
outputs/claim_sample.csv    500 simulated claims per scenario, component by component, for audit
METHODOLOGY.md              logic flow, equations, validation, limitations
```

## Using your own data

The model is only as good as its inputs. The sourced figures (length of rental, daily rates, policy limits, inspection wait) are public. The scenario probabilities are assumptions. To make this a real study, replace them with rates from your own claims system:

| Config key | What to measure in your data |
|---|---|
| `p_inspection_wait` | Share of repairable rentals where the insurer's inspection was not done at intake |
| `p_reconciliation` | Share of rentals that needed a supplement or estimate reconciliation |
| `p_post_ready_drift` | Share of rentals with rental days recorded after the repair-complete date |
| `p_extension_without_auth` | Share of rentals extended with no documented re-authorization |
| `tl_settlement_lag_max_days` | Days from total-loss determination to settlement, and its spread |
| `first_party_share` | Share of rental payouts made under the insured's own coverage vs. third-party loss of use |
| `daily_market_rate_usd` | Actual billed daily rates on your rentals |
| `adjuster_loaded_hourly_usd` | Fully loaded cost per adjuster hour |

Then rerun. The tests will flag any inputs that break the calibration.

## Sources for the sourced inputs

- Enterprise Rent-A-Car Length of Rental, Q2 2026 (U.S.): [report PDF](https://www.repairerdrivennews.com/wp-content/uploads/2026/08/US-English_Enterprise-LOR-Report_Q2-2026.pdf) and [summary](https://www.repairerdrivennews.com/2026/08/12/length-of-rental-levels-off-q2-over-q2-to-15-1-days/)
- Enterprise Q3 2025 LOR report, which says shops wait 4.6 days on average for an insurer's in-shop inspection: [report PDF](https://www.enterprise.ca/content/dam/ent-brand/LOB/ReplacementResources/q3-2025/26_ENT_N02497_RLD-LOR-Q3-2025_USA.pdf)
- Mitchell, reconciliation time: [article](https://www.mitchell.com/print/pdf/node/25006)
- Daily rental rates, citing Fidelity: [FinanceBuzz](https://financebuzz.com/will-insurance-pay-rental-car-during-repairs)
- Typical daily caps and policy example: [MoneyGeek](https://www.moneygeek.com/insurance/auto/does-it-cover-rental-car-costs/)
- 30-day maximum on most rental reimbursement: [Experian](https://www.experian.com/blogs/ask-experian/how-long-will-insurance-pay-for-rental-car-after-accident/)

## Caveats

- **Scenario probabilities are assumptions, not measurements.** The baseline controllable share (19.6%) is backed out of the observed average using those assumptions. Treat it as a model output, not a finding.
- **Enterprise data is one rental company's billed days,** including direct-billed rentals. It is a strong proxy for repair cycle time but is not an industry census.
- **Sources differ slightly on one figure.** A Q2 2026 summary reports non-drivable LOR as 20.7 days, down 0.1 from Q2 2025. A 2025 report gives 20.7 for Q2 2025. The model uses 20.7. A 0.1-day difference has negligible effect.
- **Rental take-up is not modeled.** The model covers claims where the insured did rent. Whether a customer rents at all is a separate question.
- **Legal rules vary.** Third-party loss-of-use rules, deductibles and daily caps differ by state. The uncapped third-party channel is a simplification.
- Not actuarial or legal advice.
