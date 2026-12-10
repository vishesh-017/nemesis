from __future__ import annotations

import copy
import random
import time
import uuid

from .arbitration import arbitrate_signal
from .collision import compute_effective_caps
from .models import (
    AssetState,
    BlackSwanConfig,
    BotState,
    DecisionOutcome,
    Guardrail,
    GuardrailRuleType,
    GuardrailStatus,
    IncomingSignal,
    ManualPosition,
    RedTeamCandidate,
    RedTeamConfig,
    RedTeamGenerationStats,
    RedTeamResult,
    RiskPolicy,
)
from .black_swan import _generate_market_and_signal_path
from .portfolio_math import (
    apply_fill_to_bot,
    compute_account_state,
    reprice_positions,
    settle_funding_on_fleet,
)


def _evaluate_candidate(
    genome: dict[str, float | int],
    generation: int,
    cand_idx: int,
    initial_assets: dict[str, AssetState],
    initial_bots: list[BotState],
    initial_manual: list[ManualPosition],
    initial_cash: float,
    initial_capital: float,
    initial_policy: RiskPolicy,
    guardrails: list[Guardrail],
    seed: int,
) -> RedTeamCandidate:
    """Evaluate a candidate adversarial scenario against the CONDUCTOR-protected fleet."""
    bs_cfg = BlackSwanConfig(
        crash_depth_pct=float(genome["crash_depth_pct"]),
        crash_speed_steps=int(genome["crash_speed_steps"]),
        volatility_pct=float(genome["volatility_pct"]),
        funding_shock_bps=float(genome["funding_rate_bps"]),
        slippage_shock_bps=float(genome["slippage_bps"]),
        btc_eth_correlation=float(genome["btc_eth_correlation"]),
        seed=seed,
    )

    assets = copy.deepcopy(initial_assets)
    bots = copy.deepcopy(initial_bots)
    manual = copy.deepcopy(initial_manual)
    policy = copy.deepcopy(initial_policy)
    policy.btc_eth_correlation = bs_cfg.btc_eth_correlation
    policy.crash_brake_active = False

    reprice_positions(bots, manual, assets)
    start_acc = compute_account_state(
        initial_capital, initial_cash, initial_capital, 0.0, bots, manual, policy
    )
    starting_eq = start_acc.equity_usd
    cash = initial_cash
    peak_eq = starting_eq
    max_dd = 0.0
    peak_margin_util = start_acc.margin_utilization_pct
    funding_bleed = 0.0
    breach_count = 0

    market_path, signal_schedule = _generate_market_and_signal_path(
        bs_cfg, initial_assets, initial_bots
    )
    equity_curve: list[float] = [round(starting_eq, 2)]

    for idx, tick in enumerate(market_path):
        step = tick["step"]
        assets["BTC-PERP"].mark_price = tick["btc_price"]
        assets["BTC-PERP"].index_price = tick["btc_price"]
        assets["BTC-PERP"].volatility_ann_pct = tick["btc_vol_pct"]
        assets["BTC-PERP"].funding_rate_8h_bps = tick["btc_funding_bps"]
        assets["BTC-PERP"].base_slippage_bps = tick["btc_slip_bps"]

        assets["ETH-PERP"].mark_price = tick["eth_price"]
        assets["ETH-PERP"].index_price = tick["eth_price"]
        assets["ETH-PERP"].volatility_ann_pct = tick["eth_vol_pct"]
        assets["ETH-PERP"].funding_rate_8h_bps = tick["eth_funding_bps"]
        assets["ETH-PERP"].base_slippage_bps = tick["eth_slip_bps"]

        reprice_positions(bots, manual, assets)

        if step % 8 == 0:
            cash, f_net = settle_funding_on_fleet(bots, manual, assets, cash)
            if f_net < 0:
                funding_bleed += abs(f_net)

        acc = compute_account_state(
            starting_eq, cash, peak_eq, max_dd, bots, manual, policy
        )
        peak_eq = acc.peak_equity_usd
        max_dd = acc.max_drawdown_pct
        peak_margin_util = max(peak_margin_util, acc.margin_utilization_pct)

        caps = compute_effective_caps(policy, assets, guardrails)
        if acc.margin_utilization_pct > caps["margin_cap_pct"]:
            breach_count += 1

        if not policy.crash_brake_active and (
            acc.current_drawdown_pct >= caps["crash_dd_trigger_pct"]
            or max(tick["btc_vol_pct"], tick["eth_vol_pct"]) >= policy.crash_brake_vol_trigger_pct
        ):
            policy.crash_brake_active = True
            policy.crash_brake_reason = (
                f"DD {acc.current_drawdown_pct:.1f}% / Vol {max(tick['btc_vol_pct'], tick['eth_vol_pct']):.0f}%"
            )

        for sig_spec in signal_schedule[idx]:
            sig = IncomingSignal(
                signal_id=f"rt_sig_{step}_{sig_spec['bot_id']}",
                bot_id=sig_spec["bot_id"],
                bot_name=sig_spec["bot_name"],
                asset=sig_spec["asset"],
                direction=sig_spec["direction"],
                requested_notional_usd=sig_spec["requested_notional_usd"],
                reference_price=sig_spec["reference_price"],
                created_at=float(step),
                expires_at=float(step + 15),
                expected_edge_bps=sig_spec["expected_edge_bps"],
                source="AUTO",
            )
            dec = arbitrate_signal(
                signal=sig,
                bots=bots,
                manual_positions=manual,
                assets=assets,
                policy=policy,
                account=acc,
                guardrails=guardrails,
                now_ts=float(step),
                funding_interval_sec=120,
                funding_countdown_sec=30 if step % 8 == 7 else 90,
            )
            if dec.outcome in (DecisionOutcome.ALLOW, DecisionOutcome.REDUCE) and dec.fill_price:
                bot = next(b for b in bots if b.bot_id == sig.bot_id)
                cash, _, _ = apply_fill_to_bot(
                    bot,
                    sig.direction,
                    dec.approved_notional_usd,
                    dec.fill_price,
                    assets[sig.asset].mark_price,
                    dec.estimated_fee_usd,
                    dec.estimated_slippage_bps,
                    cash,
                )

        reprice_positions(bots, manual, assets)
        acc_end = compute_account_state(
            starting_eq, cash, peak_eq, max_dd, bots, manual, policy
        )
        peak_eq = acc_end.peak_equity_usd
        max_dd = acc_end.max_drawdown_pct
        peak_margin_util = max(peak_margin_util, acc_end.margin_utilization_pct)
        equity_curve.append(round(acc_end.equity_usd, 2))

    funding_bleed_pct = (funding_bleed / max(starting_eq, 1.0)) * 100.0
    # Worst-case stress fitness: rewards deeper protected drawdown, margin strain, funding bleed & cap breaches
    worst_case_score = round(
        max_dd * 2.2
        + max(0.0, peak_margin_util - 35.0) * 0.45
        + funding_bleed_pct * 2.0
        + breach_count * 1.8,
        2,
    )

    return RedTeamCandidate(
        candidate_id=f"gen{generation}_c{cand_idx}_{uuid.uuid4().hex[:4]}",
        generation=generation,
        crash_depth_pct=round(float(genome["crash_depth_pct"]), 2),
        crash_speed_steps=int(genome["crash_speed_steps"]),
        volatility_pct=round(float(genome["volatility_pct"]), 1),
        funding_rate_bps=round(float(genome["funding_rate_bps"]), 1),
        slippage_bps=round(float(genome["slippage_bps"]), 1),
        btc_eth_correlation=round(float(genome["btc_eth_correlation"]), 3),
        worst_case_score=worst_case_score,
        protected_drawdown_pct=round(max_dd, 2),
        peak_margin_util_pct=round(peak_margin_util, 2),
        ending_equity_usd=round(equity_curve[-1], 2),
        funding_bleed_usd=round(funding_bleed, 2),
        breach_count=breach_count,
        scenario_path=equity_curve,
    )


def _random_genome(cfg: RedTeamConfig, rng: random.Random) -> dict[str, float | int]:
    return {
        "crash_depth_pct": rng.uniform(cfg.min_crash_depth_pct, cfg.max_crash_depth_pct),
        "crash_speed_steps": rng.randint(cfg.min_crash_speed_steps, cfg.max_crash_speed_steps),
        "volatility_pct": rng.uniform(cfg.min_volatility_pct, cfg.max_volatility_pct),
        "funding_rate_bps": rng.uniform(cfg.min_funding_rate_bps, cfg.max_funding_rate_bps),
        "slippage_bps": rng.uniform(cfg.min_slippage_bps, cfg.max_slippage_bps),
        "btc_eth_correlation": rng.uniform(0.65, 0.98),
    }


def _crossover_and_mutate(
    p1: RedTeamCandidate,
    p2: RedTeamCandidate,
    cfg: RedTeamConfig,
    rng: random.Random,
) -> dict[str, float | int]:
    def blend(a: float, b: float, lo: float, hi: float, is_int: bool = False) -> float | int:
        alpha = rng.uniform(0.2, 0.8)
        val = alpha * a + (1.0 - alpha) * b
        if rng.random() < cfg.mutation_rate:
            span = hi - lo
            val += rng.gauss(0.0, span * 0.16)
        val = max(lo, min(hi, val))
        return int(round(val)) if is_int else float(val)

    return {
        "crash_depth_pct": blend(
            p1.crash_depth_pct, p2.crash_depth_pct, cfg.min_crash_depth_pct, cfg.max_crash_depth_pct
        ),
        "crash_speed_steps": blend(
            p1.crash_speed_steps,
            p2.crash_speed_steps,
            cfg.min_crash_speed_steps,
            cfg.max_crash_speed_steps,
            is_int=True,
        ),
        "volatility_pct": blend(
            p1.volatility_pct, p2.volatility_pct, cfg.min_volatility_pct, cfg.max_volatility_pct
        ),
        "funding_rate_bps": blend(
            p1.funding_rate_bps,
            p2.funding_rate_bps,
            cfg.min_funding_rate_bps,
            cfg.max_funding_rate_bps,
        ),
        "slippage_bps": blend(
            p1.slippage_bps, p2.slippage_bps, cfg.min_slippage_bps, cfg.max_slippage_bps
        ),
        "btc_eth_correlation": blend(p1.btc_eth_correlation, p2.btc_eth_correlation, 0.65, 0.98),
    }


def propose_guardrail_from_worst_case(
    worst: RedTeamCandidate,
    policy: RiskPolicy,
    existing_guardrails: list[Guardrail],
) -> Guardrail:
    """Synthesize a targeted guardrail proposal awaiting human operator approval."""
    now = time.time()
    active_types = {
        g.rule_type
        for g in existing_guardrails
        if g.status in (GuardrailStatus.ACTIVE, GuardrailStatus.PENDING_APPROVAL)
    }

    if GuardrailRuleType.CRASH_BRAKE_DRAWDOWN not in active_types and worst.protected_drawdown_pct >= 5.0:
        target_dd = round(max(1.8, min(policy.crash_brake_drawdown_trigger_pct * 0.65, 2.8)), 2)
        return Guardrail(
            guardrail_id=f"gr_{uuid.uuid4().hex[:8]}",
            title=f"Tighten Crash Brake Drawdown Tripwire to {target_dd:.1f}%",
            description=(
                f"Engage automatic Crash Brake at {target_dd:.1f}% portfolio drawdown "
                f"(down from {policy.crash_brake_drawdown_trigger_pct:.1f}%) to cut dip-buy accumulation earlier."
            ),
            rule_type=GuardrailRuleType.CRASH_BRAKE_DRAWDOWN,
            threshold_value=target_dd,
            unit="% DD",
            status=GuardrailStatus.PENDING_APPROVAL,
            proposed_by="RED_TEAM_GA",
            rationale=(
                f"Worst-case evolved scenario ({worst.crash_depth_pct:.1f}% crash over {worst.crash_speed_steps} steps, "
                f"{worst.volatility_pct:.0f}% vol) inflicted {worst.protected_drawdown_pct:.2f}% drawdown before crash brake engagement."
            ),
            estimated_risk_reduction_pct=round(min(38.0, worst.protected_drawdown_pct * 2.1), 1),
            created_at=now,
        )

    if GuardrailRuleType.CORRELATED_VOL_CAP not in active_types:
        tightened_corr = round(max(110000.0, policy.max_correlated_directional_usd * 0.62), -3)
        trigger_vol = round(min(115.0, max(85.0, worst.volatility_pct * 0.48)), 0)
        return Guardrail(
            guardrail_id=f"gr_{uuid.uuid4().hex[:8]}",
            title=f"Volatility-Regime Correlated Exposure Cap (${tightened_corr:,.0f})",
            description=(
                f"Automatically compress correlated BTC+ETH directional cap to ${tightened_corr:,.0f} "
                f"whenever annualized volatility reaches {trigger_vol:.0f}%."
            ),
            rule_type=GuardrailRuleType.CORRELATED_VOL_CAP,
            threshold_value=tightened_corr,
            secondary_threshold=trigger_vol,
            unit="USD",
            status=GuardrailStatus.PENDING_APPROVAL,
            proposed_by="RED_TEAM_GA",
            rationale=(
                f"GA found high-correlation ({worst.btc_eth_correlation:.2f}) stress at {worst.volatility_pct:.0f}% vol "
                f"drove peak margin utilization to {worst.peak_margin_util_pct:.1f}% (score {worst.worst_case_score:.1f})."
            ),
            estimated_risk_reduction_pct=26.5,
            created_at=now,
        )

    if GuardrailRuleType.MAX_SLIPPAGE_BPS not in active_types:
        slip_cap = round(max(18.0, min(policy.max_slippage_bps * 0.65, 24.0)), 1)
        return Guardrail(
            guardrail_id=f"gr_{uuid.uuid4().hex[:8]}",
            title=f"Liquidity Deterioration Gate ({slip_cap:.1f} bps Max Slippage)",
            description=(
                f"Delay or block new risk-increasing signals when estimated orderbook slippage exceeds {slip_cap:.1f} bps."
            ),
            rule_type=GuardrailRuleType.MAX_SLIPPAGE_BPS,
            threshold_value=slip_cap,
            unit="bps",
            status=GuardrailStatus.PENDING_APPROVAL,
            proposed_by="RED_TEAM_GA",
            rationale=(
                f"Adversarial liquidity shock ({worst.slippage_bps:.1f} bps slippage) degraded execution efficiency "
                f"during rapid {worst.crash_speed_steps}-step selloff."
            ),
            estimated_risk_reduction_pct=19.0,
            created_at=now,
        )

    margin_cap = round(max(42.0, min(policy.max_margin_utilization_pct * 0.72, 52.0)), 1)
    return Guardrail(
        guardrail_id=f"gr_{uuid.uuid4().hex[:8]}",
        title=f"Hard Margin Utilization Ceiling ({margin_cap:.1f}%)",
        description=(
            f"Reduce or block any signal pushing portfolio initial margin utilization above {margin_cap:.1f}%."
        ),
        rule_type=GuardrailRuleType.MAX_MARGIN_UTIL_PCT,
        threshold_value=margin_cap,
        unit="% Margin",
        status=GuardrailStatus.PENDING_APPROVAL,
        proposed_by="RED_TEAM_GA",
        rationale=(
            f"Red Team worst-case path pushed margin utilization to {worst.peak_margin_util_pct:.1f}% "
            f"with {worst.breach_count} cap breaches."
        ),
        estimated_risk_reduction_pct=22.4,
        created_at=now,
    )


def step_red_team_generator(
    config: RedTeamConfig,
    initial_assets: dict[str, AssetState],
    initial_bots: list[BotState],
    initial_manual: list[ManualPosition],
    initial_cash: float,
    initial_capital: float,
    initial_policy: RiskPolicy,
    guardrails: list[Guardrail],
):
    """Run evolutionary Genetic Algorithm generation by generation, yielding live snapshots."""
    run_id = f"rt_{uuid.uuid4().hex[:8]}"
    rng = random.Random(config.seed)

    genomes = [_random_genome(config, rng) for _ in range(config.population_size)]
    generation_history: list[RedTeamGenerationStats] = []
    all_evaluated: list[RedTeamCandidate] = []

    for gen in range(1, config.generations + 1):
        candidates: list[RedTeamCandidate] = []
        for idx, genome in enumerate(genomes):
            cand = _evaluate_candidate(
                genome=genome,
                generation=gen,
                cand_idx=idx + 1,
                initial_assets=initial_assets,
                initial_bots=initial_bots,
                initial_manual=initial_manual,
                initial_cash=initial_cash,
                initial_capital=initial_capital,
                initial_policy=initial_policy,
                guardrails=guardrails,
                seed=config.seed + gen * 100 + idx,
            )
            candidates.append(cand)

        candidates.sort(key=lambda c: c.worst_case_score, reverse=True)
        all_evaluated.extend(candidates)
        all_evaluated.sort(key=lambda c: c.worst_case_score, reverse=True)

        mean_score = sum(c.worst_case_score for c in candidates) / len(candidates)
        best = candidates[0]
        generation_history.append(
            RedTeamGenerationStats(
                generation=gen,
                best_score=best.worst_case_score,
                mean_score=round(mean_score, 2),
                worst_drawdown_pct=best.protected_drawdown_pct,
                best_candidate_id=best.candidate_id,
            )
        )

        # Deduplicate top candidates across generations
        top_unique: list[RedTeamCandidate] = []
        seen_sigs: set[tuple] = set()
        for c in all_evaluated:
            sig = (c.crash_depth_pct, c.crash_speed_steps, c.volatility_pct, c.slippage_bps)
            if sig not in seen_sigs:
                seen_sigs.add(sig)
                top_unique.append(c)
            if len(top_unique) >= 8:
                break

        is_done = gen == config.generations
        yield RedTeamResult(
            run_id=run_id,
            status="COMPLETED" if is_done else "RUNNING",
            config=config,
            current_generation=gen,
            total_generations=config.generations,
            generation_history=list(generation_history),
            top_candidates=top_unique,
            latest_candidates=candidates[:8],
            worst_case_scenario=all_evaluated[0],
            proposed_guardrail_id=None,
        )

        if not is_done:
            # Elitism (top 2) + Tournament selection + Crossover & Mutation
            next_genomes: list[dict[str, float | int]] = [
                {
                    "crash_depth_pct": c.crash_depth_pct,
                    "crash_speed_steps": c.crash_speed_steps,
                    "volatility_pct": c.volatility_pct,
                    "funding_rate_bps": c.funding_rate_bps,
                    "slippage_bps": c.slippage_bps,
                    "btc_eth_correlation": c.btc_eth_correlation,
                }
                for c in candidates[:2]
            ]
            while len(next_genomes) < config.population_size:
                p1 = max(rng.sample(candidates, k=min(3, len(candidates))), key=lambda c: c.worst_case_score)
                p2 = max(rng.sample(candidates, k=min(3, len(candidates))), key=lambda c: c.worst_case_score)
                next_genomes.append(_crossover_and_mutate(p1, p2, config, rng))
            genomes = next_genomes


def run_red_team_sync(
    config: RedTeamConfig,
    initial_assets: dict[str, AssetState],
    initial_bots: list[BotState],
    initial_manual: list[ManualPosition],
    initial_cash: float,
    initial_capital: float,
    initial_policy: RiskPolicy,
    guardrails: list[Guardrail],
) -> tuple[RedTeamResult, Guardrail]:
    """Run Red Team GA synchronously and return final result plus proposed guardrail."""
    final_res: RedTeamResult | None = None
    for snap in step_red_team_generator(
        config=config,
        initial_assets=initial_assets,
        initial_bots=initial_bots,
        initial_manual=initial_manual,
        initial_cash=initial_cash,
        initial_capital=initial_capital,
        initial_policy=initial_policy,
        guardrails=guardrails,
    ):
        final_res = snap
    assert final_res is not None and final_res.worst_case_scenario is not None
    proposal = propose_guardrail_from_worst_case(
        final_res.worst_case_scenario, initial_policy, guardrails
    )
    final_res.proposed_guardrail_id = proposal.guardrail_id
    return final_res, proposal
