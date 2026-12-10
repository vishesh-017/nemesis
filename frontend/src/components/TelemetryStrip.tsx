import type { ConductorSnapshot } from '../types/conductor';
import { fmtBps, fmtCountdown, fmtPct, fmtPrice, fmtUsd } from '../utils/format';

interface TelemetryStripProps {
  snapshot: ConductorSnapshot;
}

export function TelemetryStrip({ snapshot }: TelemetryStripProps) {
  const btc = snapshot.assets.find((a) => a.symbol === 'BTC-PERP')!;
  const eth = snapshot.assets.find((a) => a.symbol === 'ETH-PERP')!;
  const { account, collision, funding, guardrails } = snapshot;

  const activeGuardrails = guardrails.filter((g) => g.status === 'ACTIVE').length;
  const pendingGuardrails = guardrails.filter((g) => g.status === 'PENDING_APPROVAL').length;

  const corrUtilClass =
    collision.correlated_cap_utilization_pct >= 95
      ? 'text-neg'
      : collision.correlated_cap_utilization_pct >= 80
        ? 'text-warn'
        : 'text-pos';

  const marginUtilClass =
    account.margin_utilization_pct >= collision.margin_cap_pct
      ? 'text-neg'
      : account.margin_utilization_pct >= collision.margin_cap_pct * 0.8
        ? 'text-warn'
        : '';

  return (
    <section className="telemetry-strip" aria-label="Live simulated market and portfolio telemetry">
      <div className="telemetry-cell">
        <span className="telemetry-label">BTC-PERP [SIM]</span>
        <div className="telemetry-value">
          <span>{fmtPrice(btc.mark_price)}</span>
          <span className={`telemetry-sub ${btc.change_pct >= 0 ? 'text-pos' : 'text-neg'}`}>
            {fmtPct(btc.change_pct, true)}
          </span>
        </div>
        <span className="telemetry-sub">
          Vol {btc.volatility_ann_pct.toFixed(1)}% · Fund {fmtBps(btc.funding_rate_8h_bps, true)}
        </span>
      </div>

      <div className="telemetry-cell">
        <span className="telemetry-label">ETH-PERP [SIM]</span>
        <div className="telemetry-value">
          <span>{fmtPrice(eth.mark_price)}</span>
          <span className={`telemetry-sub ${eth.change_pct >= 0 ? 'text-pos' : 'text-neg'}`}>
            {fmtPct(eth.change_pct, true)}
          </span>
        </div>
        <span className="telemetry-sub">
          Vol {eth.volatility_ann_pct.toFixed(1)}% · Fund {fmtBps(eth.funding_rate_8h_bps, true)}
        </span>
      </div>

      <div className="telemetry-cell">
        <span className="telemetry-label">Portfolio Equity</span>
        <div className="telemetry-value">
          <span>{fmtUsd(account.equity_usd, false, 2)}</span>
          <span className={`telemetry-sub ${account.unrealized_pnl_usd >= 0 ? 'text-pos' : 'text-neg'}`}>
            {fmtUsd(account.unrealized_pnl_usd, true, 0)} uPnL
          </span>
        </div>
        <span className="telemetry-sub">
          Cash {fmtUsd(account.cash_balance_usd)} · DD {account.current_drawdown_pct.toFixed(2)}%
        </span>
      </div>

      <div className="telemetry-cell">
        <span className="telemetry-label">Margin & Leverage</span>
        <div className="telemetry-value">
          <span className={marginUtilClass}>{account.margin_utilization_pct.toFixed(1)}%</span>
          <span className="telemetry-sub">/{collision.margin_cap_pct.toFixed(0)}% cap</span>
        </div>
        <span className="telemetry-sub">
          Free {fmtUsd(account.available_margin_usd)} · {account.leverage.toFixed(2)}x
        </span>
      </div>

      <div className="telemetry-cell">
        <span className="telemetry-label">Correlated Cluster</span>
        <div className="telemetry-value">
          <span className={corrUtilClass}>{fmtUsd(collision.correlated_directional_exposure_usd)}</span>
          <span className={`telemetry-sub ${corrUtilClass}`}>
            {collision.correlated_cap_utilization_pct.toFixed(1)}%
          </span>
        </div>
        <span className="telemetry-sub">
          Cap {fmtUsd(collision.correlated_cap_usd)} · ρ={collision.effective_correlation.toFixed(2)}
        </span>
      </div>

      <div className="telemetry-cell">
        <span className="telemetry-label">Funding Clock [SIM]</span>
        <div className="telemetry-value">
          <span>{fmtCountdown(funding.countdown_seconds)}</span>
          <span className={`telemetry-sub ${funding.net_projected_funding_usd >= 0 ? 'text-pos' : 'text-neg'}`}>
            {fmtUsd(funding.net_projected_funding_usd, true, 2)}
          </span>
        </div>
        <span className="telemetry-sub">
          Settled #{funding.settlement_count} · {fmtUsd(funding.total_funding_settled_usd, true, 2)}
        </span>
      </div>

      <div className="telemetry-cell">
        <span className="telemetry-label">Guardrails & Brake</span>
        <div className="telemetry-value">
          <span className={snapshot.policy.crash_brake_active ? 'text-neg' : 'text-pos'}>
            {snapshot.policy.crash_brake_active ? 'BRAKE ON' : 'NOMINAL'}
          </span>
          {pendingGuardrails > 0 && (
            <span className="pill pill-pending">{pendingGuardrails} PENDING</span>
          )}
        </div>
        <span className="telemetry-sub">
          {activeGuardrails} active · {collision.warnings.length} warnings
        </span>
      </div>
    </section>
  );
}
