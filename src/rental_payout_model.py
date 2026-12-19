#!/usr/bin/env python3
"""Rental payout leakage model.

Estimates what rental reimbursement and third-party loss-of-use cost an
insurer, and how much of that cost comes from rental days the insurer
could have controlled.

Three scenarios run on the same simulated claims (common random numbers),
so the gaps between scenarios come from the policy, not from sampling noise.

Standard library only (Python 3.8+). Same seed and config give the same output.

    python src/rental_payout_model.py
    python src/rental_payout_model.py --claims 50000 --seed 7
    python src/rental_payout_model.py --no-sensitivity
"""

import argparse
import copy
import csv
import json
import math
import os
import random

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "config", "assumptions.json")
OUT_DIR = os.path.join(ROOT, "outputs")

TYPES = ("drivable", "non_drivable", "total_loss")
ORDER = ("industry_baseline", "controlled", "no_due_diligence")
LABELS = {
    "industry_baseline": "Industry baseline",
    "controlled": "Due diligence done",
    "no_due_diligence": "No due diligence",
}
DRAW_NAMES = (
    "u_type", "u_party", "u_rate", "u_insp", "u_recon", "u_recon_amt",
    "u_drift", "u_drift_amt", "u_ext", "u_ext_amt", "u_tl_amt",
)

TABLE_ROWS = [
    ("Mean rental days", "mean_rental_days", "{:.1f}"),
    ("90th percentile rental days", "p90_rental_days", "{:.1f}"),
    ("Insurer-controllable days (per claim)", "insurer_controllable_days", "{:.2f}"),
    ("Controllable share of rental days", "controllable_share_pct", "{:.1f}%"),
    ("Avg first-party payout (per first-party claim)", "mean_first_party_payout", "${:,.0f}"),
    ("Avg third-party loss-of-use payout (per third-party claim)", "mean_third_party_payout", "${:,.0f}"),
    ("Avg insurer outflow (per rental claim, all channels)", "mean_insurer_outflow_per_claim", "${:,.0f}"),
    ("Avg customer gap (per first-party claim)", "mean_customer_gap_first_party", "${:,.0f}"),
    ("Adjuster hours per claim", "mean_adjuster_hours_per_claim", "{:.2f}"),
    ("Adjuster cost per claim", "mean_adjuster_cost_per_claim", "${:,.0f}"),
    ("Total cost per claim (outflow + adjuster)", "mean_total_cost_per_claim", "${:,.0f}"),
    ("Total cost per 10,000 claims", "total_cost_per_10k_claims", "${:,.0f}"),
    ("Adjuster FTE-equivalent per 10,000 claims", "adjuster_fte_per_10k_claims", "{:.2f}"),
]

SENSITIVITY_CASES = [
    ("Market rate multiplier", ["market_rate_multiplier"], 0.8, 1.2),
    ("First-party share of rentals (low = more third-party)", ["first_party_share"], 0.5, 0.9),
    ("Total-loss share of rentals", ["total_loss_share"], 0.10, 0.25),
    ("Repair-time spread (CV)", ["repair_time_cv"], 0.25, 0.50),
    ("First-party daily limit (USD)", ["first_party_daily_limit_usd"], 30, 50),
    ("Adjuster loaded hourly cost (USD)", ["adjuster_loaded_hourly_usd"], 35, 60),
    ("No-DD extension-without-authorization probability", ["scenarios", "no_due_diligence", "p_extension_without_auth"], 0.10, 0.40),
    ("No-DD post-ready drift probability", ["scenarios", "no_due_diligence", "p_post_ready_drift"], 0.50, 0.90),
    ("Controlled reconciliation probability", ["scenarios", "controlled", "p_reconciliation"], 0.04, 0.15),
]


# ---------------------------------------------------------------------------
# Configuration and derived quantities
# ---------------------------------------------------------------------------

def load_config(path=CONFIG_PATH):
    with open(path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    validate_config(cfg)
    return cfg


def derive_mix(cfg):
    """Split rentals into drivable / non-drivable / total loss.

    Total-loss share is an input. The drivable and non-drivable split is
    solved so the blended mean equals the observed overall LOR.
    """
    lor = cfg["observed_lor_days"]
    w_tl = cfg["total_loss_share"]
    rest = 1.0 - w_tl
    w_nd = (lor["overall"] - w_tl * lor["total_loss"] - rest * lor["drivable"]) / (
        lor["non_drivable"] - lor["drivable"]
    )
    return {"drivable": rest - w_nd, "non_drivable": w_nd, "total_loss": w_tl}


def expected_leakage(sc, cfg):
    """Expected insurer-controllable days per rental, by rental type.

    Mirrors the random draws in run_scenario, so the simulation can be
    checked against these expected values.
    """
    inspection = cfg["inspection_wait_days"]
    rec_lo, rec_hi = cfg["reconciliation_extra_days"]
    ext_lo, ext_hi = sc["extension_days"]
    out = {}
    for t in TYPES:
        repairable = t != "total_loss"
        e = 0.0
        if repairable:
            e += sc["p_inspection_wait"] * sc["inspection_wait_factor"] * inspection
            e += sc["p_reconciliation"] * (rec_lo + rec_hi) / 2.0
        e += sc["p_post_ready_drift"] * sc["drift_max_days"] / 2.0
        e += sc["p_extension_without_auth"] * (ext_lo + ext_hi) / 2.0
        if not repairable:
            e += sc["tl_settlement_lag_max_days"] / 2.0
        out[t] = e
    return out


def necessary_days(cfg):
    """Repair-driven days per type, backed out of the observed LOR.

    Uses the baseline scenario's expected leakage. Controlled and no-DD
    scenarios keep the same necessary days, so they change waiting and
    leakage only, not repair time.
    """
    leak = expected_leakage(cfg["scenarios"]["industry_baseline"], cfg)
    lor = cfg["observed_lor_days"]
    return {t: lor[t] - leak[t] for t in TYPES}


def validate_config(cfg):
    lor = cfg["observed_lor_days"]
    for t in TYPES + ("overall",):
        if lor[t] <= 0:
            raise ValueError(f"observed LOR for {t} must be positive")
    if not 0 <= cfg["total_loss_share"] < 1:
        raise ValueError("total_loss_share must be in [0, 1)")
    if not 0 <= cfg["first_party_share"] <= 1:
        raise ValueError("first_party_share must be in [0, 1]")
    if cfg["repair_time_cv"] <= 0:
        raise ValueError("repair_time_cv must be positive")
    for name in ORDER:
        if name not in cfg["scenarios"]:
            raise ValueError(f"missing scenario: {name}")
    for name, sc in cfg["scenarios"].items():
        for key, value in sc.items():
            if key.startswith("p_") and not 0 <= value <= 1:
                raise ValueError(f"{name}.{key} must be a probability in [0, 1]")
    mix = derive_mix(cfg)
    if min(mix.values()) < 0:
        raise ValueError("observed LOR figures imply a negative share of some rental type; check inputs")
    if min(necessary_days(cfg).values()) <= 0:
        raise ValueError("leakage assumptions exceed observed rental days; lower them")


# ---------------------------------------------------------------------------
# Simulation
# ---------------------------------------------------------------------------

def draw_claims(n, seed):
    """Fixed random draws, one set per claim. Every scenario reuses them."""
    rng = random.Random(seed)
    draws = []
    for _ in range(n):
        d = {name: rng.random() for name in DRAW_NAMES}
        d["z_need"] = rng.gauss(0.0, 1.0)
        draws.append(d)
    return draws


def run_scenario(cfg, name, draws):
    sc = cfg["scenarios"][name]
    mix = derive_mix(cfg)
    need = necessary_days(cfg)
    sigma = math.sqrt(math.log(1.0 + cfg["repair_time_cv"] ** 2))
    rate_lo = cfg["daily_market_rate_usd"]["low"]
    rate_hi = cfg["daily_market_rate_usd"]["high"]
    rate_mult = cfg.get("market_rate_multiplier", 1.0)
    fp_share = cfg["first_party_share"]
    fp_limit = cfg["first_party_daily_limit_usd"]
    fp_max_benefit = cfg["first_party_max_benefit_usd"]
    fp_max_days = cfg["first_party_max_days"]
    ins_days = cfg["inspection_wait_days"]
    rec_lo, rec_hi = cfg["reconciliation_extra_days"]
    ext_lo, ext_hi = sc["extension_days"]
    p_tl = mix["total_loss"]
    p_nd_cut = p_tl + mix["non_drivable"]
    p_insp = sc["p_inspection_wait"] * sc["inspection_wait_factor"]
    rate_factor = (1.0 - sc["negotiated_discount"]) * rate_mult

    rows = []
    for i, d in enumerate(draws):
        if d["u_type"] < p_tl:
            t = "total_loss"
        elif d["u_type"] < p_nd_cut:
            t = "non_drivable"
        else:
            t = "drivable"
        repairable = t != "total_loss"

        # Lognormal with mean = need[t] and CV = repair_time_cv.
        necessary = need[t] * math.exp(sigma * d["z_need"] - sigma * sigma / 2.0)

        insp = ins_days if (repairable and d["u_insp"] < p_insp) else 0.0
        recon = (rec_lo + (rec_hi - rec_lo) * d["u_recon_amt"]) if (
            repairable and d["u_recon"] < sc["p_reconciliation"]) else 0.0
        drift = sc["drift_max_days"] * d["u_drift_amt"] if d["u_drift"] < sc["p_post_ready_drift"] else 0.0
        ext = (ext_lo + (ext_hi - ext_lo) * d["u_ext_amt"]) if d["u_ext"] < sc["p_extension_without_auth"] else 0.0
        tl = sc["tl_settlement_lag_max_days"] * d["u_tl_amt"] if not repairable else 0.0

        leak = insp + recon + drift + ext + tl
        realized = necessary + leak
        daily = (rate_lo + (rate_hi - rate_lo) * d["u_rate"]) * rate_factor

        if d["u_party"] < fp_share:
            channel = "first_party"
            # Daily limit and day cap apply; the policy maximum is a ceiling.
            payout = min(min(daily, fp_limit) * min(realized, fp_max_days), fp_max_benefit)
            customer_gap = daily * realized - payout
        else:
            channel = "third_party"
            # Loss of use is paid at the reasonable rate for the days actually used. No daily cap.
            payout = daily * realized
            customer_gap = 0.0

        events = sum(1 for x in (insp, recon, drift, ext, tl) if x > 0)
        checkpoints = int(realized // sc["checkpoint_every_days"]) if sc["checkpoint_every_days"] else 0
        hours = sc["intake_hours"] + sc["exception_hours"] * events + sc["checkpoint_hours"] * checkpoints

        rows.append({
            "scenario": name,
            "claim_id": i,
            "rental_type": t,
            "channel": channel,
            "necessary_days": necessary,
            "inspection_wait_days": insp,
            "reconciliation_days": recon,
            "post_ready_drift_days": drift,
            "extension_days": ext,
            "total_loss_lag_days": tl,
            "leak_days": leak,
            "realized_days": realized,
            "daily_rate": daily,
            "insurer_payout": payout,
            "customer_gap": customer_gap,
            "ops_hours": hours,
        })
    return rows


def summarize(rows, cfg, name):
    n = len(rows)
    fp = [r for r in rows if r["channel"] == "first_party"]
    tp = [r for r in rows if r["channel"] == "third_party"]
    days = sorted(r["realized_days"] for r in rows)
    total_days = sum(days)
    controllable = sum(r["leak_days"] for r in rows)
    outflow = sum(r["insurer_payout"] for r in rows) / n
    hours = sum(r["ops_hours"] for r in rows) / n
    adjuster_cost = hours * cfg["adjuster_loaded_hourly_usd"]
    total = outflow + adjuster_cost
    return {
        "scenario": name,
        "claims": n,
        "first_party_claims": len(fp),
        "third_party_claims": len(tp),
        "mean_rental_days": total_days / n,
        "p90_rental_days": days[int(0.9 * (n - 1))],
        "insurer_controllable_days": controllable / n,
        "controllable_share_pct": 100.0 * controllable / total_days,
        "mean_first_party_payout": sum(r["insurer_payout"] for r in fp) / len(fp),
        "mean_third_party_payout": sum(r["insurer_payout"] for r in tp) / len(tp),
        "mean_insurer_outflow_per_claim": outflow,
        "mean_customer_gap_first_party": sum(r["customer_gap"] for r in fp) / len(fp),
        "mean_adjuster_hours_per_claim": hours,
        "mean_adjuster_cost_per_claim": adjuster_cost,
        "mean_total_cost_per_claim": total,
        "outflow_per_10k_claims": outflow * 10000,
        "total_cost_per_10k_claims": total * 10000,
        "adjuster_fte_per_10k_claims": hours * 10000 / cfg["productive_hours_per_fte"],
    }


def run_all(cfg, n, seed):
    draws = draw_claims(n, seed)
    results, sample = [], {}
    for name in ORDER:
        rows = run_scenario(cfg, name, draws)
        results.append(summarize(rows, cfg, name))
        sample[name] = rows
    return results, sample


# ---------------------------------------------------------------------------
# Sensitivity
# ---------------------------------------------------------------------------

def set_path(cfg, path, value):
    c = copy.deepcopy(cfg)
    node = c
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return c


def cost_of_skipping_dd(cfg, n, seed):
    results, _ = run_all(cfg, n, seed)
    by = {r["scenario"]: r for r in results}
    return by["no_due_diligence"]["mean_total_cost_per_claim"] - by["controlled"]["mean_total_cost_per_claim"]


def run_sensitivity(cfg, n, seed):
    rows = []
    for label, path, lo, hi in SENSITIVITY_CASES:
        c_lo = cost_of_skipping_dd(set_path(cfg, path, lo), n, seed)
        c_hi = cost_of_skipping_dd(set_path(cfg, path, hi), n, seed)
        rows.append({
            "input": label,
            "low_value": lo,
            "high_value": hi,
            "cost_of_skipping_dd_at_low": c_lo,
            "cost_of_skipping_dd_at_high": c_hi,
            "swing": abs(c_hi - c_lo),
        })
    rows.sort(key=lambda r: -r["swing"])
    return rows


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def write_csv(path, rows):
    if not rows:
        return
    fields = list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})


def build_markdown(by, n, seed, sens_rows):
    base = by["industry_baseline"]["mean_total_cost_per_claim"]
    ctrl = by["controlled"]["mean_total_cost_per_claim"]
    nodd = by["no_due_diligence"]["mean_total_cost_per_claim"]
    lines = [
        "# Rental payout leakage: model output",
        "",
        f"Claims simulated per scenario: {n:,}. Seed: {seed}. All figures are model estimates driven by the inputs in `config/assumptions.json`.",
        "",
        "| Metric | " + " | ".join(LABELS[s] for s in ORDER) + " |",
        "|---|" + "---:|" * len(ORDER),
    ]
    for label, key, fmt in TABLE_ROWS:
        cells = [fmt.format(by[s][key]) for s in ORDER]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "## Due diligence economics",
        "",
        f"- Doing due diligence instead of the current baseline saves about ${base - ctrl:,.0f} per rental claim, or ${(base - ctrl) * 10000:,.0f} per 10,000 claims, after adjuster cost.",
        f"- Skipping due diligence costs about ${nodd - ctrl:,.0f} more per rental claim than doing it, or ${(nodd - ctrl) * 10000:,.0f} per 10,000 claims.",
        "",
    ]
    if sens_rows:
        lines += [
            "## Sensitivity: cost of skipping due diligence (per rental claim)",
            "",
            "Each input is moved alone, holding the rest at base values. Sorted by swing.",
            "",
            "| Input | Low value | High value | Cost at low | Cost at high | Swing |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for r in sens_rows:
            lines.append(
                f"| {r['input']} | {r['low_value']} | {r['high_value']} | "
                f"${r['cost_of_skipping_dd_at_low']:,.0f} | ${r['cost_of_skipping_dd_at_high']:,.0f} | "
                f"${r['swing']:,.0f} |"
            )
        lines.append("")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--claims", type=int, default=10000, help="simulated rental claims per scenario")
    ap.add_argument("--seed", type=int, default=42, help="random seed")
    ap.add_argument("--sample-size", type=int, default=500, help="claims written to claim_sample.csv per scenario")
    ap.add_argument("--sensitivity-claims", type=int, default=5000, help="claims per sensitivity run")
    ap.add_argument("--no-sensitivity", action="store_true", help="skip the sensitivity table")
    ap.add_argument("--out", default=OUT_DIR, help="output directory")
    args = ap.parse_args(argv)

    cfg = load_config()
    results, sample = run_all(cfg, args.claims, args.seed)
    by = {r["scenario"]: r for r in results}

    os.makedirs(args.out, exist_ok=True)
    write_csv(os.path.join(args.out, "scenario_summary.csv"), [by[s] for s in ORDER])

    sample_rows = []
    for s in ORDER:
        sample_rows.extend(sample[s][: args.sample_size])
    write_csv(os.path.join(args.out, "claim_sample.csv"), sample_rows)

    sens_rows = []
    if not args.no_sensitivity:
        sens_rows = run_sensitivity(cfg, args.sensitivity_claims, args.seed)
        write_csv(os.path.join(args.out, "sensitivity.csv"), sens_rows)

    text = build_markdown(by, args.claims, args.seed, sens_rows)
    with open(os.path.join(args.out, "summary.md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    print(text)


if __name__ == "__main__":
    main()
