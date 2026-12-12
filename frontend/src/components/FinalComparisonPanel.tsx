import { Award, CheckCircle2, ShieldAlert, TrendingUp } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { ConductorSnapshot } from '../types/conductor';
import { fmtPct, fmtUsd } from '../utils/format';

interface FinalComparisonPanelProps {
  snapshot: ConductorSnapshot;
  onJumpToTab?: (tab: 'BLACK_SWAN' | 'RED_TEAM') => void;
}

export function FinalComparisonPanel({ snapshot, onJumpToTab }: FinalComparisonPanelProps) {
  const bs = snapshot.black_swan;
  const rt = snapshot.red_team;
  const activeGuardrails = snapshot.guardrails.filter((g) => g.status === 'ACTIVE');
  const unp = bs.unprotected_summary;
  const prot = bs.protected_summary;
  const baseProt = bs.baseline_protected_summary ?? null;

  const hasBlackSwan = bs.status === 'COMPLETED' && unp !== null && prot !== null;
  const worst = rt.worst_case_scenario;

  const comparisonChartData = hasBlackSwan
    ? [
        {
          fleet: 'A: Uncoordinated',
          'Ending Equity ($)': unp.ending_equity_usd,
          'Max Drawdown (%)': unp.max_drawdown_pct,
        },
        ...(baseProt
          ? [
              {
                fleet: 'B: Base NEMESIS',
                'Ending Equity ($)': baseProt.ending_equity_usd,
                'Max Drawdown (%)': baseProt.max_drawdown_pct,
              },
            ]
          : []),
        {
          fleet: baseProt ? 'B+: Guarded Replay' : 'B: NEMESIS',
          'Ending Equity ($)': prot.ending_equity_usd,
          'Max Drawdown (%)': prot.max_drawdown_pct,
        },
      ]
    : [];

  return (
    <section className="panel" aria-label="Final Performance Comparison Summary">
      <div className="panel-header">
        <div className="panel-title-wrap">
          <Award size={14} className="text-allow" />
          <span className="panel-title">Final Performance Comparison (Traceable Engine Summary)</span>
          <span className="panel-subtitle">
            All metrics derived directly from SQLite scenario runs, fills, fees, funding transfers, and active guardrails
          </span>
        </div>
        <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
          <span className="pill pill-allow">{activeGuardrails.length} APPROVED GUARDRAIL(S)</span>
          <span className="pill pill-info">{snapshot.audit_logs.length} AUDIT RECORDS</span>
        </div>
      </div>

      <div className="panel-body">
        {!hasBlackSwan ? (
          <div className="alert-box warn">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontWeight: 600 }}>
                <ShieldAlert size={14} className="text-warn" />
                <span>No completed Black Swan replay yet — showing live portfolio telemetry ({snapshot.collision.correlated_cap_utilization_pct.toFixed(1)}% correlated cap).</span>
              </div>
              {onJumpToTab && (
                <div style={{ display: 'flex', gap: '6px' }}>
                  <button type="button" className="btn btn-xs btn-primary" onClick={() => onJumpToTab('BLACK_SWAN')}>
                    OPEN BLACK SWAN
                  </button>
                  <button type="button" className="btn btn-xs" onClick={() => onJumpToTab('RED_TEAM')}>
                    OPEN RED TEAM
                  </button>
                </div>
              )}
            </div>
          </div>
        ) : (
          <>
            <div className={baseProt ? 'grid-3' : 'grid-2'}>
              <div className="alert-box critical">
                <div className="field-label" style={{ color: '#f87171' }}>
                  Portfolio A · Uncoordinated Execution
                </div>
                <div className="mono" style={{ fontSize: '16px', fontWeight: 700 }}>
                  {fmtUsd(unp.ending_equity_usd, false, 2)}
                </div>
                <div className="mono text-sec" style={{ fontSize: '11.5px' }}>
                  Net P&amp;L: <strong className={unp.net_pnl_usd >= 0 ? 'text-pos' : 'text-neg'}>{fmtUsd(unp.net_pnl_usd, true, 2)}</strong> ({fmtPct(unp.net_pnl_pct, true)})
                </div>
                <div className="mono text-sec" style={{ fontSize: '11px' }}>
                  Max Drawdown: <strong className="text-neg">{unp.max_drawdown_pct.toFixed(2)}%</strong> · Peak Exp {fmtUsd(unp.peak_exposure_usd)}
                </div>
                <div className="mono text-muted" style={{ fontSize: '10.5px' }}>
                  Fills {unp.fills_executed} · Fees+Slip {fmtUsd(unp.fees_and_slippage_usd, false, 2)} · Fund {fmtUsd(unp.funding_net_usd, true, 2)}
                </div>
              </div>

              {baseProt && (
                <div className="alert-box warn">
                  <div className="field-label" style={{ color: '#fbbf24' }}>
                    Portfolio B · Baseline NEMESIS (Pre-Guardrail)
                  </div>
                  <div className="mono" style={{ fontSize: '16px', fontWeight: 700 }}>
                    {fmtUsd(baseProt.ending_equity_usd, false, 2)}
                  </div>
                  <div className="mono text-sec" style={{ fontSize: '11.5px' }}>
                    Net P&amp;L: <strong className={baseProt.net_pnl_usd >= 0 ? 'text-pos' : 'text-warn'}>{fmtUsd(baseProt.net_pnl_usd, true, 2)}</strong> ({fmtPct(baseProt.net_pnl_pct, true)})
                  </div>
                  <div className="mono text-sec" style={{ fontSize: '11px' }}>
                    Max Drawdown: <strong className="text-warn">{baseProt.max_drawdown_pct.toFixed(2)}%</strong> · Peak Exp {fmtUsd(baseProt.peak_exposure_usd)}
                  </div>
                  <div className="mono text-muted" style={{ fontSize: '10.5px' }}>
                    Blk {baseProt.signals_blocked} · Red {baseProt.signals_reduced} · Fees+Slip {fmtUsd(baseProt.fees_and_slippage_usd, false, 2)}
                  </div>
                </div>
              )}

              <div className="alert-box allow">
                <div className="field-label" style={{ color: '#34d399', display: 'flex', alignItems: 'center', gap: '5px' }}>
                  <CheckCircle2 size={12} />
                  {baseProt
                    ? 'Portfolio B+ · NEMESIS + Human-Approved Guardrail'
                    : 'Portfolio B · NEMESIS Arbitrated'}
                </div>
                <div className="mono" style={{ fontSize: '16px', fontWeight: 700 }}>
                  {fmtUsd(prot.ending_equity_usd, false, 2)}
                </div>
                <div className="mono text-sec" style={{ fontSize: '11.5px' }}>
                  Net P&amp;L: <strong className={prot.net_pnl_usd >= 0 ? 'text-pos' : 'text-warn'}>{fmtUsd(prot.net_pnl_usd, true, 2)}</strong> ({fmtPct(prot.net_pnl_pct, true)})
                </div>
                <div className="mono text-sec" style={{ fontSize: '11px' }}>
                  Max Drawdown: <strong className="text-pos">{prot.max_drawdown_pct.toFixed(2)}%</strong> · Capital Saved vs A:{' '}
                  <strong className={bs.capital_saved_usd >= 0 ? 'text-pos' : 'text-neg'}>{fmtUsd(bs.capital_saved_usd, true, 2)}</strong>
                </div>
                <div className="mono text-muted" style={{ fontSize: '10.5px' }}>
                  {baseProt
                    ? `Guardrail Lift vs Base: ${fmtUsd(bs.guardrail_delta_usd ?? 0, true, 2)} (${(bs.guardrail_drawdown_reduction_pct ?? 0).toFixed(2)}% less DD)`
                    : `Calm Sacrificed ${fmtUsd(bs.profit_sacrificed_calm_usd, false, 2)} · Crash Avoided ${fmtUsd(bs.losses_avoided_crash_usd, true, 2)}`}
                </div>
              </div>
            </div>

            <div className="grid-2">
              <div style={{ height: '215px', minWidth: 0 }}>
                <div className="field-label" style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
                  <TrendingUp size={12} className="text-allow" />
                  Final Ending Equity ($) &amp; Max Drawdown (%) by Fleet Architecture
                </div>
                <ResponsiveContainer width="100%" height="90%">
                  <BarChart data={comparisonChartData} margin={{ top: 8, right: 16, left: 8, bottom: 4 }}>
                    <CartesianGrid stroke="#1c212c" strokeDasharray="3 3" />
                    <XAxis dataKey="fleet" stroke="#94a3b8" fontSize={10.5} />
                    <YAxis
                      yAxisId="eq"
                      stroke="#64748b"
                      fontSize={10.5}
                      width={56}
                      domain={['auto', 'auto']}
                      tickFormatter={(v: number) => `$${(v / 1000).toFixed(0)}k`}
                    />
                    <YAxis
                      yAxisId="dd"
                      orientation="right"
                      stroke="#64748b"
                      fontSize={10.5}
                      width={42}
                      tickFormatter={(v: number) => `${v.toFixed(0)}%`}
                    />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0c0e13',
                        borderColor: '#2c3445',
                        fontSize: '11px',
                        fontFamily: 'JetBrains Mono, monospace',
                      }}
                    />
                    <Legend wrapperStyle={{ fontSize: '10.5px' }} />
                    <Bar yAxisId="eq" dataKey="Ending Equity ($)" fill="#10b981" />
                    <Bar yAxisId="dd" dataKey="Max Drawdown (%)" fill="#f59e0b" />
                  </BarChart>
                </ResponsiveContainer>
              </div>

              <div
                style={{
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border-subtle)',
                  padding: '10px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '7px',
                }}
              >
                <div className="field-label" style={{ marginBottom: 0 }}>
                  Governance, Calm Opportunity Cost &amp; Adversarial Traceability
                </div>
                <div className="mono text-sec" style={{ fontSize: '11.5px' }}>
                  Scenario: BTC <strong>-{bs.config.btc_crash_pct.toFixed(1)}%</strong> / ETH{' '}
                  <strong>-{bs.config.eth_crash_pct.toFixed(1)}%</strong> over{' '}
                  <strong>{bs.config.crash_speed_steps}</strong> crash steps ({bs.config.volatility_pct.toFixed(0)}% vol,{' '}
                  {bs.config.slippage_shock_bps.toFixed(0)} bps slip shock)
                </div>
                <div className="mono text-sec" style={{ fontSize: '11.5px' }}>
                  Trade-Off Accounting: Calm Profit Sacrificed{' '}
                  <strong className="text-warn">{fmtUsd(bs.profit_sacrificed_calm_usd, false, 2)}</strong> vs Crash Losses Avoided{' '}
                  <strong className="text-pos">{fmtUsd(bs.losses_avoided_crash_usd, true, 2)}</strong>
                </div>
                {worst && (
                  <div className="mono text-sec" style={{ fontSize: '11.5px' }}>
                    Red Team Worst-Case Genome: Score <strong className="text-neg">{worst.worst_case_score.toFixed(2)}</strong>{' '}
                    (-{worst.crash_depth_pct.toFixed(1)}% in {worst.crash_speed_steps} steps, {worst.volatility_pct.toFixed(0)}% vol)
                  </div>
                )}
                {activeGuardrails.length > 0 ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', marginTop: '2px' }}>
                    {activeGuardrails.map((g) => (
                      <div
                        key={g.guardrail_id}
                        className="mono"
                        style={{
                          fontSize: '11px',
                          padding: '5px 8px',
                          background: 'rgba(16, 185, 129, 0.08)',
                          border: '1px solid var(--accent-allow-border)',
                        }}
                      >
                        <strong className="text-pos">[ACTIVE] {g.title}</strong>
                        {g.impact_report && (
                          <div className="text-muted" style={{ fontSize: '10.5px' }}>
                            Crash DD Lift +{g.impact_report.drawdown_improvement_pct.toFixed(2)}% ({fmtUsd(g.impact_report.crash_capital_saved_usd, true, 2)}) · Calm Cost{' '}
                            {fmtUsd(g.impact_report.calm_opportunity_cost_usd, false, 2)} · Approved by {g.reviewed_by}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="mono text-muted" style={{ fontSize: '11px' }}>
                    No human-approved Red Team guardrails currently active.
                  </div>
                )}
              </div>
            </div>
          </>
        )}
      </div>
    </section>
  );
}
