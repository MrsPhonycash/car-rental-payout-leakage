# Methodology

This document explains how the model works, what each step assumes, and how it was checked. The code is in `src/rental_payout_model.py`. Inputs are in `config/assumptions.json`.

## Question

When an insurer does not verify a rental (estimate, repair plan, end date, extensions), how much more does it pay, and what happens to adjuster workload? The model compares three practices on the same simulated claims:

1. **Industry baseline.** Current practice, calibrated to observed length of rental (LOR).
2. **Due diligence done.** Verification at intake, authorized days with an end date, scheduled inspection, checkpoints, total-loss settlement SLA.
3. **No due diligence.** A stress case: no verification, no end date, no checkpoints, extensions without re-authorization.

## Logic flow

```
inputs (config)
  │
  ├─► validate            probabilities in [0,1]; mix feasible; leakage < observed days
  ├─► derive mix          total-loss share (input) → drivable / non-drivable split (solved)
  ├─► necessary days      observed LOR − expected baseline leakage, by rental type
  │
  ├─► draw claims         one fixed set of random numbers per claim (common random numbers)
  │
  ├─► for each scenario:
  │     assign type → necessary days (lognormal, mean fixed)
  │     add leakage: inspection wait, reconciliation, post-ready drift,
  │                  unauthorized extension, total-loss settlement lag
  │     realized days = necessary + leakage
  │     channel: first-party (capped) or third-party (uncapped)
  │     payout, customer gap, adjuster hours
  │
  ├─► summarize           means, p90, controllable share, payouts, cost per claim, FTE
  ├─► due diligence economics   baseline − controlled;  no-DD − controlled
  └─► sensitivity         one input at a time → change in cost of skipping due diligence
```

## Step by step

### 1. Derive the rental mix

Observed overall LOR is a weighted average of the three rental types:

    overall = w_d · drivable + w_nd · non_drivable + w_tl · total_loss

The total-loss share `w_tl` is an input. The non-drivable share is solved so the blend equals the observed overall. Drivable is the remainder.

With the Q2 2026 inputs (overall 15.1, drivable 14.1, non-drivable 20.7, total loss 13.7) and `w_tl = 0.15`, the solved mix is about 69% drivable, 16% non-drivable, 15% total loss.

### 2. Back out necessary repair days

Observed LOR includes waiting. Necessary days are what remains after expected leakage is removed:

    necessary_t = observed_t − E[leakage_t | baseline]

Expected leakage comes from the baseline scenario's probabilities (section 3). Controlled and no-DD scenarios use the same necessary days. Due diligence changes waiting, not repair time. This is deliberately conservative: a verified DRP plan could also shorten repairs, and the model does not credit that.

### 3. Leakage components

Each rental can pick up five kinds of insurer-controllable days:

| Component | Applies to | Trigger | Days if triggered |
|---|---|---|---|
| Inspection wait | Repairable | Probability `p_inspection_wait × factor` | Fixed 4.6 (sourced) |
| Reconciliation | Repairable | Probability `p_reconciliation` | Uniform 3–5 (sourced) |
| Post-ready drift | All | Probability `p_post_ready_drift` | Uniform 0 to `drift_max_days` |
| Extension without authorization | All | Probability `p_extension_without_auth` | Uniform over `extension_days` |
| Total-loss settlement lag | Total loss | Always | Uniform 0 to `tl_settlement_lag_max_days` |

Expected leakage per type is the sum of trigger probability times expected days for each component. `expected_leakage()` computes it, and the test suite checks the simulation against it.

### 4. Realized days

    necessary = need_t · exp(σZ − σ²/2),   Z ~ N(0,1),   σ = sqrt(ln(1 + CV²))
    realized  = necessary + leakage

The lognormal has mean `need_t` and coefficient of variation `CV`. Its mean stays fixed while the spread changes.

### 5. Payouts by channel

Rentals are split between two channels, because they have different rules:

- **First-party rental reimbursement** (the insured's own coverage). Daily limit, day cap and policy maximum apply:

      payout_fp = min( min(rate, daily_limit) · min(realized, max_days), max_benefit )
      customer_gap = rate · realized − payout_fp

- **Third-party loss of use** (the at-fault party's insurer pays the other side's rental). No cap in the model. Some states require liability coverage for this without a deductible:

      payout_tp = rate · realized

The channel split is an input (`first_party_share`, default 0.7).

Rate for each claim is drawn from the sourced market range ($50–$80 a day), then multiplied by `(1 − negotiated_discount) × market_rate_multiplier`. A negotiated discount applies in the controlled scenario.

### 6. Adjuster workload

    hours = intake + exception_hours · (number of triggered exceptions) + checkpoint_hours · floor(realized / checkpoint_every_days)

Exceptions are the leakage events (inspection, reconciliation, drift, unauthorized extension, total-loss lag). Each one generates a touch. Checkpoints only apply in the controlled scenario.

### 7. Costs and FTE

    outflow_per_claim  = mean(insurer payout across all rentals)
    adjuster_cost      = mean(hours) · loaded_hourly_rate
    total_cost         = outflow_per_claim + adjuster_cost
    FTE per 10,000     = mean(hours) · 10,000 / productive_hours_per_fte

**Due diligence dividend** (cost of skipping it):

    dividend = total_cost(no DD) − total_cost(due diligence done)

## Design choices

- **Common random numbers.** Every scenario uses the same draws for each claim. Differences between scenarios reflect the policy, not sampling noise. This is why 10,000 claims give stable comparisons.
- **Observed LOR is the anchor.** The baseline matches it by construction. The useful check is that the simulation reproduces the expected values, not that it matches the baseline.
- **Two channels, not one.** Blending everything into one payout would hide the main finding: first-party caps protect against rate, not duration. The uncapped channel carries most of the exposure.
- **Adjuster time is counted.** Due diligence adds touches. The model shows the trade-off instead of assuming verification is free.

## Validation

`tests/test_model.py` runs 8 checks on a 20,000-claim draw:

| Check | What it confirms |
|---|---|
| Mix sums to 1 and reproduces observed overall | Mix math is right |
| Baseline mean days ≈ observed overall (±0.15) | Calibration holds |
| Simulated leakage ≈ expected leakage per scenario (±0.1) | Simulation implements the stated probabilities |
| First-party payouts respect daily limit and max benefit | Caps are applied |
| Third-party payouts are uncapped and equal rate × days | Uncapped channel behaves as specified |
| Controls reduce controllable days, and no-DD increases them | Scenario ordering is right |
| Same seed gives identical output | Reproducibility |
| Invalid probability raises an error | Config validation works |

Run with `python3 -m unittest discover -s tests -v`.

## Limitations

1. **Leakage probabilities are not measured.** This is the largest source of uncertainty. The sensitivity table shows the effect of the most important ones. The ranking can change with real data.
2. **The baseline controllable share is inferred.** It depends on the assumed baseline probabilities and is not observed directly.
3. **One rental company's data is the anchor.** Enterprise LOR reflects its billed days, including direct-billed rentals. It is a strong proxy for cycle time, not an industry census.
4. **Repair time is held constant.** A better DRP or parts process could shorten repairs. Those gains are excluded, so savings are conservative on that front.
5. **Take-up is not modeled.** Every rental in the model exists. Whether a customer rents at all is a separate decision.
6. **State law is simplified.** Loss-of-use rules, deductibles and caps vary by state. The uncapped third-party channel is a stylized treatment.
7. **Customer behavior is not modeled.** Customer gap is tracked as a cost to the insured. Complaints, retention and litigation effects are not included.

## Sources

Sourced inputs are listed with URLs in `config/assumptions.json` and in the README. In summary:

- Enterprise Rent-A-Car, Length of Rental Q2 2026 (U.S.): overall, drivable, non-drivable, total loss
- Enterprise Q3 2025 LOR report: shops report waiting 4.6 days on average for an insurer's in-shop inspection
- Mitchell: reconciliation adding 3 to 5 days
- FinanceBuzz (citing Fidelity): daily rental rate range
- MoneyGeek: typical $30–$50 daily caps; example policy
- Experian: most rental reimbursement capped at 30 days
- Auto Rental News: loss-of-use claims are a recognized rental-company recovery route, and some states require liability coverage for rental obligations without a deductible
- Insurance Institute of Canada (Canadian Underwriter): longer rentals can lead to secondary claims on the rental vehicle, which motivates the drift and extension components
