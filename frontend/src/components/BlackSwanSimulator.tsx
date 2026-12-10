import { useState } from 'react';
import { Flame } from 'lucide-react';
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { BlackSwanConfig, BlackSwanResult } from '../types/conductor';
import { fmtPct, fmtUsd } from '../utils/format';

interface BlackSwanSimulatorProps {
  blackSwan: BlackSwanResult;
  onRunBlackSwan: (config: BlackSwanConfig) => Promise<void>;
}

export function BlackSwanSimulator({
  blackSwan,
  onRunBlackSwan,
}: BlackSwanSimulatorProps) {
  const [crashDepth, setCrashDepth] = useState(String(blackSwan.config.crash_depth_pct));
  const [volatility, setVolatility] = useState(String(blackSwan.config.volatility_pct));
  const [crashSpeed, setCrashSpeed] = useState(String(blackSwan.config.crash_speed_steps));
  const [fundingShock, setFundingShock] = useState(String(blackSwan.config.funding_shock_bps));
  const [slippageShock, setSlippageShock] = useState(String(blackSwan.config.slippage_shock_bps));
  const [correlation, setCorrelation] = useState(String(blackSwan.config.btc_eth_correlation));
  const [seed, setSeed] = useState(String(blackSwan.config.seed));

  const isRunning = blackSwan.status === 'RUNNING';
  const unp = blackSwan.unprotected_summary;
  const prot = blackSwan.protected_summary;

  const handleTrigger = async () => {
    await onRunBlackSwan({
      crash_depth_pct: Math.max(5, Math.min(65, Number(crashDepth) || 28)),
      volatility_pct: Math.max(60, Math.min(380, Number(volatility) || 185)),
      crash_speed_steps: Math.max(8, Math.min(80, Number(crashSpeed) || 30)),
      funding_shock_bps: Math.max(-200, Math.min(200, Number(fundingShock) || -65)),
      slippage_shock_bps: Math.max(5, Math.min(300, Number(slippageShock) || 75)),
      btc_eth_correlation: Math.max(0.4, Math.min(0.99, Number(correlation) || 0.92)),
      seed: Math.max(1, Number(seed) || 42),
    });
  };

  return (
    <section className="panel" aria-label="Black Swan Simulator">
      <div className="panel-header">
        <div className="panel-title-wrap">
          <span className="panel-title">5. Black Swan Twin-Fleet Simulator</span>
          <span className="panel-subtitle">
            Identical starting capital, bots &amp; market events · Unprotected vs CONDUCTOR-Protected
          </span>
        </div>
        <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
          <span
            className={`pill ${
              blackSwan.status === 'RUNNING'
                ? 'pill-warn'
                : blackSwan.status === 'COMPLETED'
                  ? 'pill-allow'
                  : ''
            }`}
          >
            {blackSwan.status === 'RUNNING'
              ? `SIMULATING STEP ${blackSwan.current_step} / ${blackSwan.total_steps}`
              : blackSwan.status}
          </span>
          <button
            type="button"
            className="btn btn-danger"
            disabled={isRunning}
            onClick={handleTrigger}
            style={{ fontWeight: 700, letterSpacing: '0.06em' }}
          >
            <Flame size={13} />
            {isRunning ? 'RUNNING SCENARIO...' : 'TRIGGER BLACK SWAN'}
          </button>
        </div>
      </div>

      <div className="panel-body">
        {/* Scenario Parameter Controls */}
        <div
          style={{
            background: 'var(--bg-elevated)',
            border: '1px solid var(--border-subtle)',
            padding: '10px',
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(125px, 1fr))',
            gap: '8px',
          }}
        >
          <div>
            <label className="field-label" htmlFor="bs-crash-depth">Crash Depth (%)</label>
            <input
              id="bs-crash-depth"
              type="number"
              className="input"
              min={5}
              max={65}
              step="any"
              value={crashDepth}
              onChange={(e) => setCrashDepth(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="bs-vol">Volatility (% Ann.)</label>
            <input
              id="bs-vol"
              type="number"
              className="input"
              min={60}
              max={380}
              step="any"
              value={volatility}
              onChange={(e) => setVolatility(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="bs-speed">Crash Speed (Steps)</label>
            <input
              id="bs-speed"
              type="number"
              className="input"
              min={5}
              max={80}
              step={1}
              value={crashSpeed}
              onChange={(e) => setCrashSpeed(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="bs-fund-shock">Funding Shock (bps)</label>
            <input
              id="bs-fund-shock"
              type="number"
              className="input"
              min={-200}
              max={200}
              step="any"
              value={fundingShock}
              onChange={(e) => setFundingShock(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="bs-slip-shock">Slippage Shock (bps)</label>
            <input
              id="bs-slip-shock"
              type="number"
              className="input"
              min={5}
              max={300}
              step="any"
              value={slippageShock}
              onChange={(e) => setSlippageShock(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="bs-corr">Crisis Corr (ρ)</label>
            <input
              id="bs-corr"
              type="number"
              className="input"
              min={0.4}
              max={0.99}
              step="any"
              value={correlation}
              onChange={(e) => setCorrelation(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="bs-seed">Path Seed</label>
            <input
              id="bs-seed"
              type="number"
              className="input"
              min={1}
              max={99999}
              step={1}
              value={seed}
              onChange={(e) => setSeed(e.target.value)}
            />
          </div>
        </div>

        {blackSwan.steps.length === 0 ? (
          <div className="alert-box" style={{ textAlign: 'center', padding: '20px' }}>
            <div style={{ fontWeight: 600 }}>Ready for Twin-Fleet Stress Test</div>
            <div className="text-sec" style={{ fontSize: '12px' }}>
              Configure crash depth, volatility, speed, funding shock, and slippage above, then click{' '}
              <strong style={{ color: '#f87171' }}>TRIGGER BLACK SWAN</strong> to run identical market events against both Fleet A (Unprotected) and Fleet B (CONDUCTOR-Protected).
            </div>
          </div>
        ) : (
          <>
            {/* Twin-Fleet KPI Comparison */}
            {unp && prot && (
              <div className="grid-3">
                <div className="alert-box critical">
                  <div className="field-label" style={{ color: '#f87171' }}>
                    Fleet A: Unprotected Fleet
                  </div>
                  <div className="mono" style={{ fontSize: '16px', fontWeight: 700 }}>
                    {fmtUsd(unp.ending_equity_usd, false, 2)}{' '}
                    <span className="text-neg" style={{ fontSize: '12px' }}>
                      ({fmtUsd(unp.net_pnl_usd, true)} / {fmtPct(unp.net_pnl_pct, true)})
                    </span>
                  </div>
                  <div className="mono text-sec" style={{ fontSize: '11px' }}>
                    Max DD: <strong className="text-neg">{unp.max_drawdown_pct.toFixed(2)}%</strong> · Peak Exp:{' '}
                    {fmtUsd(unp.peak_exposure_usd)} ·{' '}
                    {unp.liquidated ? (
                      <strong className="text-neg">LIQUIDATED @ STEP {unp.liquidation_step}</strong>
                    ) : (
                      <span>SURVIVED</span>
                    )}
                  </div>
                  <div className="mono text-muted" style={{ fontSize: '10.5px' }}>
                    Signals: {unp.signals_allowed} Allowed / {unp.signals_blocked} Bot-Cap Blocked · Friction{' '}
                    {fmtUsd(unp.fees_and_slippage_usd)}
                  </div>
                </div>

                <div className="alert-box allow">
                  <div className="field-label" style={{ color: '#34d399' }}>
                    Fleet B: CONDUCTOR-Protected Fleet
                  </div>
                  <div className="mono" style={{ fontSize: '16px', fontWeight: 700 }}>
                    {fmtUsd(prot.ending_equity_usd, false, 2)}{' '}
                    <span className={prot.net_pnl_usd >= 0 ? 'text-pos' : 'text-warn'} style={{ fontSize: '12px' }}>
                      ({fmtUsd(prot.net_pnl_usd, true)} / {fmtPct(prot.net_pnl_pct, true)})
                    </span>
                  </div>
                  <div className="mono text-sec" style={{ fontSize: '11px' }}>
                    Max DD: <strong className="text-pos">{prot.max_drawdown_pct.toFixed(2)}%</strong> · Peak Exp:{' '}
                    {fmtUsd(prot.peak_exposure_usd)} · Status: <strong className="text-pos">SOLVENT</strong>
                  </div>
                  <div className="mono text-muted" style={{ fontSize: '10.5px' }}>
                    Arbitration: {prot.signals_allowed} Allow / {prot.signals_reduced} Reduce /{' '}
                    {prot.signals_blocked} Block · Friction {fmtUsd(prot.fees_and_slippage_usd)}
                  </div>
                </div>

                <div className="alert-box warn">
                  <div className="field-label" style={{ color: '#fbbf24' }}>
                    CONDUCTOR Protection Delta
                  </div>
                  <div
                    className={`mono ${blackSwan.capital_saved_usd >= 0 ? 'text-pos' : 'text-neg'}`}
                    style={{ fontSize: '16px', fontWeight: 700 }}
                  >
                    {fmtUsd(blackSwan.capital_saved_usd, true, 2)} Capital Saved
                  </div>
                  <div className="mono text-sec" style={{ fontSize: '11px' }}>
                    Drawdown Reduction:{' '}
                    <strong className="text-pos">{blackSwan.drawdown_reduction_pct.toFixed(2)}%</strong>
                  </div>
                  <div className="mono text-muted" style={{ fontSize: '10.5px' }}>
                    Identical Start: {fmtUsd(unp.starting_equity_usd, false, 2)} · Step {blackSwan.current_step}/
                    {blackSwan.total_steps}
                  </div>
                </div>
              </div>
            )}

            {/* Evolving Equity & Exposure Charts */}
            <div className="grid-2">
              <div style={{ height: '270px', minWidth: 0 }}>
                <div className="field-label">
                  Evolving Portfolio Equity Curves (Fleet A vs Fleet B)
                </div>
                <ResponsiveContainer width="100%" height="92%">
                  <LineChart data={blackSwan.steps}>
                    <CartesianGrid stroke="#1c212c" strokeDasharray="3 3" />
                    <XAxis dataKey="step" stroke="#64748b" fontSize={10.5} />
                    <YAxis
                      stroke="#64748b"
                      fontSize={10.5}
                      domain={['auto', 'auto']}
                      tickFormatter={(v: number) => `$${(v / 1000).toFixed(0)}k`}
                    />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0c0e13',
                        borderColor: '#2c3445',
                        fontSize: '11px',
                        fontFamily: 'JetBrains Mono, monospace',
                      }}
                      formatter={(val: number) => fmtUsd(val, false, 2)}
                    />
                    <Legend wrapperStyle={{ fontSize: '11px' }} />
                    <Line
                      type="monotone"
                      dataKey="unprotected_equity"
                      name="Fleet A: Unprotected Equity"
                      stroke="#ef4444"
                      strokeWidth={2}
                      dot={false}
                      isAnimationActive={false}
                    />
                    <Line
                      type="monotone"
                      dataKey="protected_equity"
                      name="Fleet B: CONDUCTOR-Protected Equity"
                      stroke="#10b981"
                      strokeWidth={2}
                      dot={false}
                      isAnimationActive={false}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>

              <div style={{ height: '270px', minWidth: 0 }}>
                <div className="field-label">
                  Gross Exposure ($) &amp; Max Drawdown Evolution
                </div>
                <ResponsiveContainer width="100%" height="92%">
                  <ComposedChart data={blackSwan.steps}>
                    <CartesianGrid stroke="#1c212c" strokeDasharray="3 3" />
                    <XAxis dataKey="step" stroke="#64748b" fontSize={10.5} />
                    <YAxis
                      yAxisId="exp"
                      stroke="#64748b"
                      fontSize={10.5}
                      tickFormatter={(v: number) => `$${(v / 1000).toFixed(0)}k`}
                    />
                    <YAxis
                      yAxisId="dd"
                      orientation="right"
                      stroke="#64748b"
                      fontSize={10.5}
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
                    <Legend wrapperStyle={{ fontSize: '11px' }} />
                    <Area
                      yAxisId="exp"
                      type="monotone"
                      dataKey="unprotected_exposure_usd"
                      name="Fleet A Exposure ($)"
                      stroke="#ef4444"
                      fill="rgba(239, 68, 68, 0.14)"
                      isAnimationActive={false}
                    />
                    <Area
                      yAxisId="exp"
                      type="monotone"
                      dataKey="protected_exposure_usd"
                      name="Fleet B Exposure ($)"
                      stroke="#10b981"
                      fill="rgba(16, 185, 129, 0.14)"
                      isAnimationActive={false}
                    />
                    <Line
                      yAxisId="dd"
                      type="monotone"
                      dataKey="unprotected_drawdown_pct"
                      name="Fleet A DD %"
                      stroke="#f87171"
                      strokeWidth={1.8}
                      strokeDasharray="4 2"
                      dot={false}
                      isAnimationActive={false}
                    />
                    <Line
                      yAxisId="dd"
                      type="monotone"
                      dataKey="protected_drawdown_pct"
                      name="Fleet B DD %"
                      stroke="#fbbf24"
                      strokeWidth={1.8}
                      strokeDasharray="4 2"
                      dot={false}
                      isAnimationActive={false}
                    />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            </div>

            {/* Signal Decision Comparison Table */}
            <div>
              <div className="field-label" style={{ marginBottom: '5px' }}>
                Identical Signal Stream — Fleet A vs Fleet B Execution Comparison
              </div>
              <div className="table-wrap" style={{ maxHeight: '240px', overflowY: 'auto' }}>
                <table className="term-table">
                  <thead>
                    <tr>
                      <th>Step</th>
                      <th>Bot</th>
                      <th>Asset / Dir</th>
                      <th className="num-right">Requested</th>
                      <th>Fleet A (Unprotected)</th>
                      <th>Fleet B (CONDUCTOR)</th>
                      <th>CONDUCTOR Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {blackSwan.decision_comparisons.map((d, i) => (
                      <tr key={`${d.step}_${d.bot_name}_${i}`}>
                        <td className="mono">#{d.step}</td>
                        <td>{d.bot_name}</td>
                        <td className="mono">
                          {d.asset} {d.direction}
                        </td>
                        <td className="num-right">{fmtUsd(d.requested_usd)}</td>
                        <td className="mono">
                          <span
                            className={`pill ${
                              d.unprotected_action === 'ALLOW' ? 'pill-allow' : 'pill-block'
                            }`}
                          >
                            {d.unprotected_action} ({fmtUsd(d.unprotected_fill_usd)})
                          </span>
                        </td>
                        <td className="mono">
                          <span
                            className={`pill ${
                              d.protected_action === 'ALLOW'
                                ? 'pill-allow'
                                : d.protected_action === 'REDUCE'
                                  ? 'pill-reduce'
                                  : 'pill-block'
                            }`}
                          >
                            {d.protected_action} ({fmtUsd(d.protected_fill_usd)})
                          </span>
                        </td>
                        <td className="text-sec" style={{ fontSize: '11px' }}>
                          {d.protected_reason}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        )}
      </div>
    </section>
  );
}
