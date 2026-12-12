from __future__ import annotations

from typing import Literal

from .models import (
    AssetExposureSummary,
    AssetState,
    BotState,
    CollisionArithmeticItem,
    CollisionReport,
    Direction,
    Guardrail,
    GuardrailRuleType,
    GuardrailStatus,
    ManualPosition,
    PortfolioAccountState,
    RiskPolicy,
    RiskWarning,
    StrategyExposureRow,
)


def compute_effective_caps(
    policy: RiskPolicy,
    assets: dict[str, AssetState],
    guardrails: list[Guardrail],
) -> dict[str, float]:
    """Compute effective portfolio caps incorporating any human-approved active guardrails."""
    corr_cap = policy.max_correlated_directional_usd
    margin_cap = policy.max_margin_utilization_pct
    net_btc_cap = policy.max_net_btc_exposure_usd
    slippage_cap = policy.max_slippage_bps
    crash_dd_trigger = policy.crash_brake_drawdown_trigger_pct

    btc_vol = assets["BTC-PERP"].volatility_ann_pct
    eth_vol = assets["ETH-PERP"].volatility_ann_pct
    max_vol = max(btc_vol, eth_vol)

    for g in guardrails:
        if g.status != GuardrailStatus.ACTIVE:
            continue
        if g.rule_type == GuardrailRuleType.CORRELATED_VOL_CAP:
            trigger_vol = g.secondary_threshold if g.secondary_threshold is not None else 110.0
            if max_vol >= trigger_vol:
                corr_cap = min(corr_cap, g.threshold_value)
        elif g.rule_type == GuardrailRuleType.MAX_MARGIN_UTIL_PCT:
            margin_cap = min(margin_cap, g.threshold_value)
        elif g.rule_type == GuardrailRuleType.MAX_NET_BTC_USD:
            net_btc_cap = min(net_btc_cap, g.threshold_value)
        elif g.rule_type == GuardrailRuleType.MAX_SLIPPAGE_BPS:
            slippage_cap = min(slippage_cap, g.threshold_value)
        elif g.rule_type == GuardrailRuleType.CRASH_BRAKE_DRAWDOWN:
            crash_dd_trigger = min(crash_dd_trigger, g.threshold_value)

    return {
        "correlated_cap_usd": corr_cap,
        "margin_cap_pct": margin_cap,
        "net_btc_cap_usd": net_btc_cap,
        "net_eth_cap_usd": policy.max_net_eth_exposure_usd,
        "gross_cap_usd": policy.max_gross_exposure_usd,
        "slippage_cap_bps": slippage_cap,
        "crash_dd_trigger_pct": crash_dd_trigger,
    }


def _signed_term(label: str, signed_usd: float) -> str:
    sign = "+" if signed_usd >= 0 else "-"
    return f"{sign}${abs(signed_usd):,.0f} ({label})"


def compute_collision_report(
    bots: list[BotState],
    manual_positions: list[ManualPosition],
    assets: dict[str, AssetState],
    policy: RiskPolicy,
    account: PortfolioAccountState,
    guardrails: list[Guardrail],
) -> CollisionReport:
    caps = compute_effective_caps(policy, assets, guardrails)
    asset_symbols: list[Literal["BTC-PERP", "ETH-PERP"]] = ["BTC-PERP", "ETH-PERP"]

    summaries: list[AssetExposureSummary] = []
    strategy_gross = 0.0
    manual_gross = 0.0
    net_by_asset: dict[str, float] = {}
    asset_terms: dict[str, list[str]] = {"BTC-PERP": [], "ETH-PERP": []}
    asset_contributors: dict[str, list[str]] = {"BTC-PERP": [], "ETH-PERP": []}

    for sym in asset_symbols:
        strat_long = sum(
            b.position_size_usd
            for b in bots
            if b.asset == sym and b.direction == Direction.LONG
        )
        strat_short = sum(
            b.position_size_usd
            for b in bots
            if b.asset == sym and b.direction == Direction.SHORT
        )
        man_long = sum(
            m.position_size_usd
            for m in manual_positions
            if m.asset == sym and m.direction == Direction.LONG
        )
        man_short = sum(
            m.position_size_usd
            for m in manual_positions
            if m.asset == sym and m.direction == Direction.SHORT
        )

        total_long = strat_long + man_long
        total_short = strat_short + man_short
        net_exp = total_long - total_short
        gross_exp = total_long + total_short

        strategy_gross += strat_long + strat_short
        manual_gross += man_long + man_short
        net_by_asset[sym] = net_exp

        net_cap = (
            caps["net_btc_cap_usd"] if sym == "BTC-PERP" else caps["net_eth_cap_usd"]
        )
        util_pct = (abs(net_exp) / max(net_cap, 1.0)) * 100.0

        contributing: list[str] = []
        for b in bots:
            if b.asset == sym and b.position_size_usd > 0:
                signed = b.position_size_usd if b.direction == Direction.LONG else -b.position_size_usd
                asset_terms[sym].append(_signed_term(b.name, signed))
                contributing.append(f"{b.name} ({b.direction.value} ${b.position_size_usd:,.0f})")
        for m in manual_positions:
            if m.asset == sym and m.position_size_usd > 0:
                signed = m.position_size_usd if m.direction == Direction.LONG else -m.position_size_usd
                asset_terms[sym].append(_signed_term(f"Manual: {m.label}", signed))
                contributing.append(f"[Unattributed] {m.label} ({m.direction.value} ${m.position_size_usd:,.0f})")
        asset_contributors[sym] = contributing

        summaries.append(
            AssetExposureSummary(
                asset=sym,
                strategy_long_usd=round(strat_long, 2),
                strategy_short_usd=round(strat_short, 2),
                manual_long_usd=round(man_long, 2),
                manual_short_usd=round(man_short, 2),
                total_long_usd=round(total_long, 2),
                total_short_usd=round(total_short, 2),
                net_exposure_usd=round(net_exp, 2),
                gross_exposure_usd=round(gross_exp, 2),
                net_cap_usd=round(net_cap, 2),
                net_cap_utilization_pct=round(util_pct, 2),
                contributing_bots=contributing,
            )
        )

    total_gross = strategy_gross + manual_gross
    gross_cap = caps["gross_cap_usd"]
    gross_util_pct = (total_gross / max(gross_cap, 1.0)) * 100.0

    # Strategy & Unattributed breakdown rows
    strategy_rows: list[StrategyExposureRow] = []
    for b in bots:
        long_u = b.position_size_usd if b.direction == Direction.LONG else 0.0
        short_u = b.position_size_usd if b.direction == Direction.SHORT else 0.0
        net_u = long_u - short_u
        util_u = (b.position_size_usd / max(b.risk_limit_usd, 1.0)) * 100.0
        strategy_rows.append(
            StrategyExposureRow(
                source_id=b.bot_id,
                source_name=b.name,
                attributed=True,
                asset=b.asset,
                direction=b.direction,
                long_usd=round(long_u, 2),
                short_usd=round(short_u, 2),
                net_usd=round(net_u, 2),
                gross_usd=round(b.position_size_usd, 2),
                individual_limit_usd=round(b.risk_limit_usd, 2),
                individual_utilization_pct=round(util_u, 2),
                individual_status="BREACH" if b.position_size_usd > b.risk_limit_usd else "PASS",
                share_of_gross_pct=round((b.position_size_usd / max(total_gross, 1.0)) * 100.0, 2),
            )
        )
    for m in manual_positions:
        long_u = m.position_size_usd if m.direction == Direction.LONG else 0.0
        short_u = m.position_size_usd if m.direction == Direction.SHORT else 0.0
        net_u = long_u - short_u
        strategy_rows.append(
            StrategyExposureRow(
                source_id=m.position_id,
                source_name=m.label,
                attributed=False,
                asset=m.asset,
                direction=m.direction,
                long_usd=round(long_u, 2),
                short_usd=round(short_u, 2),
                net_usd=round(net_u, 2),
                gross_usd=round(m.position_size_usd, 2),
                individual_limit_usd=None,
                individual_utilization_pct=None,
                individual_status="UNATTRIBUTED",
                share_of_gross_pct=round((m.position_size_usd / max(total_gross, 1.0)) * 100.0, 2),
            )
        )

    corr = policy.btc_eth_correlation if policy.use_correlation_risk else 0.0
    btc_net = net_by_asset["BTC-PERP"]
    eth_net = net_by_asset["ETH-PERP"]
    btc_eq_cluster = abs(btc_net + corr * eth_net)
    eth_eq_cluster = abs(eth_net + corr * btc_net)
    correlated_exp = max(btc_eq_cluster, eth_eq_cluster)
    corr_cap = caps["correlated_cap_usd"]
    corr_util_pct = (correlated_exp / max(corr_cap, 1.0)) * 100.0

    # Build step-by-step arithmetic proof items
    all_contributors = asset_contributors["BTC-PERP"] + asset_contributors["ETH-PERP"]
    btc_summary = summaries[0]
    eth_summary = summaries[1]
    btc_expr = " ".join(asset_terms["BTC-PERP"]).lstrip("+") or "$0"
    eth_expr = " ".join(asset_terms["ETH-PERP"]).lstrip("+") or "$0"

    if policy.use_correlation_risk:
        if btc_eq_cluster >= eth_eq_cluster:
            corr_expr = (
                f"|BTC Net (${btc_net:+,.0f}) + ({corr:.2f} × ETH Net ${eth_net:+,.0f})| "
                f"= |${btc_net:+,.0f} + ${corr * eth_net:+,.0f}| = ${correlated_exp:,.0f}"
            )
        else:
            corr_expr = (
                f"|ETH Net (${eth_net:+,.0f}) + ({corr:.2f} × BTC Net ${btc_net:+,.0f})| "
                f"= |${eth_net:+,.0f} + ${corr * btc_net:+,.0f}| = ${correlated_exp:,.0f}"
            )
        corr_formula = "max(|BTC_net + ρ × ETH_net|, |ETH_net + ρ × BTC_net|)"
    else:
        corr_expr = (
            f"max(|BTC Net ${btc_net:+,.0f}|, |ETH Net ${eth_net:+,.0f}|) "
            f"= ${correlated_exp:,.0f} (Correlation Disabled, ρ = 0.00)"
        )
        corr_formula = "max(|BTC_net|, |ETH_net|) [Independent Assets]"

    gross_terms = [
        f"${b.position_size_usd:,.0f} ({b.name})" for b in bots if b.position_size_usd > 0
    ] + [
        f"${m.position_size_usd:,.0f} (Manual: {m.label})"
        for m in manual_positions
        if m.position_size_usd > 0
    ]
    gross_expr = (
        (" + ".join(gross_terms) if gross_terms else "$0")
        + f" = ${total_gross:,.0f} (Attributed ${strategy_gross:,.0f} + Manual ${manual_gross:,.0f})"
    )

    arithmetic_breakdown = [
        CollisionArithmeticItem(
            metric_id="btc_net",
            label="BTC-PERP Net Exposure",
            formula="Σ(BTC Longs) - Σ(BTC Shorts)",
            arithmetic_expression=f"{btc_expr} = ${btc_net:+,.0f}",
            result_usd=round(abs(btc_net), 2),
            cap_usd=btc_summary.net_cap_usd,
            headroom_usd=round(max(0.0, btc_summary.net_cap_usd - abs(btc_net)), 2),
            utilization_pct=btc_summary.net_cap_utilization_pct,
            contributing_positions=asset_contributors["BTC-PERP"],
        ),
        CollisionArithmeticItem(
            metric_id="eth_net",
            label="ETH-PERP Net Exposure",
            formula="Σ(ETH Longs) - Σ(ETH Shorts)",
            arithmetic_expression=f"{eth_expr} = ${eth_net:+,.0f}",
            result_usd=round(abs(eth_net), 2),
            cap_usd=eth_summary.net_cap_usd,
            headroom_usd=round(max(0.0, eth_summary.net_cap_usd - abs(eth_net)), 2),
            utilization_pct=eth_summary.net_cap_utilization_pct,
            contributing_positions=asset_contributors["ETH-PERP"],
        ),
        CollisionArithmeticItem(
            metric_id="total_gross",
            label="Portfolio Gross Exposure",
            formula="Σ|Bot Positions| + Σ|Manual Positions|",
            arithmetic_expression=gross_expr,
            result_usd=round(total_gross, 2),
            cap_usd=round(gross_cap, 2),
            headroom_usd=round(max(0.0, gross_cap - total_gross), 2),
            utilization_pct=round(gross_util_pct, 2),
            contributing_positions=all_contributors,
        ),
        CollisionArithmeticItem(
            metric_id="combined_risk",
            label=(
                f"Combined Correlated Risk (ρ={corr:.2f})"
                if policy.use_correlation_risk
                else "Combined Independent Directional Risk (ρ=0.00)"
            ),
            formula=corr_formula,
            arithmetic_expression=corr_expr,
            result_usd=round(correlated_exp, 2),
            cap_usd=round(corr_cap, 2),
            headroom_usd=round(max(0.0, corr_cap - correlated_exp), 2),
            utilization_pct=round(corr_util_pct, 2),
            contributing_positions=all_contributors,
        ),
    ]

    max_bot_util = max(
        ((b.position_size_usd / max(b.risk_limit_usd, 1.0)) * 100.0 for b in bots),
        default=0.0,
    )

    warnings: list[RiskWarning] = []

    # 1. Correlated directional cluster warning
    if corr_util_pct >= 75.0:
        sev: Literal["WARN", "CRITICAL"] = "CRITICAL" if corr_util_pct >= 95.0 else "WARN"
        same_sign = (btc_net >= 0 and eth_net >= 0) or (btc_net <= 0 and eth_net <= 0)
        dir_label = "LONG" if btc_net >= 0 else "SHORT"
        warnings.append(
            RiskWarning(
                warning_id="warn_correlated_cluster",
                severity=sev,
                category="CORRELATED_CLUSTER",
                title="Cross-Bot Correlated Directional Collision",
                explanation=(
                    f"Net BTC (${btc_net:+,.0f}) + {corr:.2f} correlated ETH (${eth_net:+,.0f}) "
                    f"creates ${correlated_exp:,.0f} effective {dir_label} cluster exposure "
                    f"({corr_util_pct:.1f}% of ${corr_cap:,.0f} cap)"
                    + (
                        " — bots are stacked on the same side of correlated majors."
                        if same_sign
                        else "."
                    )
                ),
                metric_actual=round(correlated_exp, 2),
                metric_limit=round(corr_cap, 2),
                utilization_pct=round(corr_util_pct, 2),
            )
        )

    # 2. Unattributed manual exposure collision
    if manual_gross > 0:
        manual_share_pct = (manual_gross / max(total_gross, 1.0)) * 100.0
        if corr_util_pct >= 70.0 or manual_share_pct >= 12.0:
            warnings.append(
                RiskWarning(
                    warning_id="warn_unattributed_manual",
                    severity="CRITICAL" if corr_util_pct >= 92.0 else "WARN",
                    category="UNATTRIBUTED_EXPOSURE",
                    title="Unattributed Manual Exposure Blind Spot",
                    explanation=(
                        f"Manual desk positions hold ${manual_gross:,.0f} ({manual_share_pct:.1f}% of total gross). "
                        f"Automated bots operate unaware of this manual risk, pushing combined correlated "
                        f"exposure to ${correlated_exp:,.0f} ({corr_util_pct:.1f}% of cap)."
                    ),
                    metric_actual=round(manual_gross, 2),
                    metric_limit=round(corr_cap, 2),
                    utilization_pct=round(corr_util_pct, 2),
                )
            )

    # 3. Per-asset net cap warnings
    for s in summaries:
        if s.net_cap_utilization_pct >= 75.0:
            warnings.append(
                RiskWarning(
                    warning_id=f"warn_net_{s.asset}",
                    severity="CRITICAL" if s.net_cap_utilization_pct >= 95.0 else "WARN",
                    category="ASSET_NET_CAP",
                    title=f"{s.asset} Net Exposure Concentration",
                    explanation=(
                        f"Combined {s.asset} net exposure is ${s.net_exposure_usd:+,.0f} "
                        f"(Bots: ${s.strategy_long_usd - s.strategy_short_usd:+,.0f}, "
                        f"Manual: ${s.manual_long_usd - s.manual_short_usd:+,.0f}), utilizing "
                        f"{s.net_cap_utilization_pct:.1f}% of the ${s.net_cap_usd:,.0f} net cap."
                    ),
                    metric_actual=round(abs(s.net_exposure_usd), 2),
                    metric_limit=round(s.net_cap_usd, 2),
                    utilization_pct=s.net_cap_utilization_pct,
                )
            )

    # 4. Gross cap warning
    if gross_util_pct >= 75.0:
        warnings.append(
            RiskWarning(
                warning_id="warn_gross_cap",
                severity="CRITICAL" if gross_util_pct >= 95.0 else "WARN",
                category="GROSS_EXPOSURE",
                title="Portfolio Gross Exposure Utilization Elevated",
                explanation=(
                    f"Aggregate gross exposure across strategies (${strategy_gross:,.0f}) and "
                    f"manual positions (${manual_gross:,.0f}) is ${total_gross:,.0f} "
                    f"({gross_util_pct:.1f}% of ${gross_cap:,.0f} cap)."
                ),
                metric_actual=round(total_gross, 2),
                metric_limit=round(gross_cap, 2),
                utilization_pct=round(gross_util_pct, 2),
            )
        )

    # 5. Margin utilization warning
    margin_cap = caps["margin_cap_pct"]
    if account.margin_utilization_pct >= margin_cap * 0.8:
        warnings.append(
            RiskWarning(
                warning_id="warn_margin_util",
                severity="CRITICAL" if account.margin_utilization_pct >= margin_cap else "WARN",
                category="MARGIN_UTILIZATION",
                title="Margin Utilization Approaching Portfolio Ceiling",
                explanation=(
                    f"Used margin is ${account.used_margin_usd:,.0f} against ${account.equity_usd:,.0f} equity "
                    f"({account.margin_utilization_pct:.1f}% vs {margin_cap:.1f}% ceiling)."
                ),
                metric_actual=round(account.margin_utilization_pct, 2),
                metric_limit=round(margin_cap, 2),
                utilization_pct=round((account.margin_utilization_pct / max(margin_cap, 1.0)) * 100.0, 2),
            )
        )

    # 6. Crash Brake active alert
    if policy.crash_brake_active:
        warnings.append(
            RiskWarning(
                warning_id="warn_crash_brake",
                severity="CRITICAL",
                category="CRASH_BRAKE",
                title="Crash Brake Engaged — Risk-Increasing Signals Halted",
                explanation=policy.crash_brake_reason
                or "Crash Brake is active; all risk-increasing orders are blocked while hedging/de-risking trades remain permitted.",
                metric_actual=round(account.current_drawdown_pct, 2),
                metric_limit=round(caps["crash_dd_trigger_pct"], 2),
                utilization_pct=100.0,
            )
        )

    illusion_detected = (max_bot_util < 85.0) and (
        corr_util_pct >= 80.0 or gross_util_pct >= 80.0
    )

    return CollisionReport(
        assets=summaries,
        strategy_attributed_gross_usd=round(strategy_gross, 2),
        unattributed_manual_gross_usd=round(manual_gross, 2),
        total_gross_exposure_usd=round(total_gross, 2),
        gross_cap_usd=round(gross_cap, 2),
        gross_cap_utilization_pct=round(gross_util_pct, 2),
        use_correlation_risk=policy.use_correlation_risk,
        effective_correlation=round(corr, 3),
        correlated_directional_exposure_usd=round(correlated_exp, 2),
        correlated_cap_usd=round(corr_cap, 2),
        correlated_cap_utilization_pct=round(corr_util_pct, 2),
        margin_utilization_pct=round(account.margin_utilization_pct, 2),
        margin_cap_pct=round(margin_cap, 2),
        illusion_of_safety_detected=illusion_detected,
        max_individual_bot_utilization_pct=round(max_bot_util, 2),
        strategy_breakdown=strategy_rows,
        arithmetic_breakdown=arithmetic_breakdown,
        warnings=warnings,
    )
