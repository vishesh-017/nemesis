import { useEffect, useState } from 'react';
import { Flame, Loader2, ShieldCheck } from 'lucide-react';
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { BlackSwanConfig, BlackSwanResult } from '../types/conductor';
import { fmtPct, fmtPrice, fmtUsd } from '../utils/format';

interface BlackSwanSimulatorProps {
  blackSwan: BlackSwanResult;
  highlighted?: boolean;
  onRunBlackSwan: (config: BlackSwanConfig) => Promise<void>;
}

export function BlackSwanSimulator({
  blackSwan,
  highlighted = false,
  onRunBlackSwan,
}: BlackSwanSimulatorProps) {
  const [btcCrash, setBtcCrash] = useState(String(blackSwan.config.btc_crash_pct));
  const [ethCrash, setEthCrash] = useState(String(blackSwan.config.eth_crash_pct));
  const [crashSpeed, setCrashSpeed] = useState(String(blackSwan.config.crash_speed_steps));
  const [volatility, setVolatility] = useState(String(blackSwan.config.volatility_pct));
  const [fundingShock, setFundingShock] = useState(String(blackSwan.config.funding_shock_bps));
  const [slippageShock, setSlippageShock] = useState(String(blackSwan.config.slippage_shock_bps));
  const [calmSteps, setCalmSteps] = useState(String(blackSwan.config.calm_steps));
  const [correlation, setCorrelation] = useState(String(blackSwan.config.btc_eth_correlation));
  const [seed, setSeed] = useState(String(blackSwan.config.seed));

  useEffect(() => {
    setBtcCrash(String(blackSwan.config.btc_crash_pct));
    setEthCrash(String(blackSwan.config.eth_crash_pct));
    setCrashSpeed(String(blackSwan.config.crash_speed_steps));
    setVolatility(String(blackSwan.config.volatility_pct));
    setFundingShock(String(blackSwan.config.funding_shock_bps));
    setSlippageShock(String(blackSwan.config.slippage_shock_bps));
    setCalmSteps(String(blackSwan.config.calm_steps));
    setCorrelation(String(blackSwan.config.btc_eth_correlation));
    setSeed(String(blackSwan.config.seed));
  }, [
    blackSwan.run_id,
    blackSwan.config.btc_crash_pct,
    blackSwan.config.eth_crash_pct,
    blackSwan.config.crash_speed_steps,
    blackSwan.config.volatility_pct,
    blackSwan.config.funding_shock_bps,
    blackSwan.config.slippage_shock_bps,
    blackSwan.config.calm_steps,
    blackSwan.config.btc_eth_correlation,
    blackSwan.config.seed,
  ]);

  const isRunning = blackSwan.status === 'RUNNING';
  const unp = blackSwan.unprotected_summary;
  const prot = blackSwan.protected_summary;
  const baseProt = blackSwan.baseline_protected_summary ?? null;

  const parseNum = (raw: string, fallback: number) => {
    const n = Number(raw);
    return Number.isFinite(n) ? n : fallback;
  };

  const applyPreset = (preset: 'CONTAGION' | 'FLASH' | 'NO_CRASH') => {
    if (preset === 'CONTAGION') {
      setBtcCrash('28');
      setEthCrash('34');
      setCrashSpeed('30');
      setVolatility('185');
      setFundingShock('-65');
      setSlippageShock('75');
      setCalmSteps('10');
      setCorrelation('0.92');
    } else if (preset === 'FLASH') {
      setBtcCrash('42');
      setEthCrash('48');
      setCrashSpeed('14');
      setVolatility('280');
      setFundingShock('-110');
      setSlippageShock('130');
      setCalmSteps('8');
      setCorrelation('0.96');
    } else {
      setBtcCrash('0');
      setEthCrash('0');
      setCrashSpeed('20');
      setVolatility('52');
      setFundingShock('1.5');
      setSlippageShock('0');
      setCalmSteps('12');
      setCorrelation('0.82');
    }
  };

  const handleTrigger = async () => {
    await onRunBlackSwan({
      btc_crash_pct: Math.max(0, Math.min(75, parseNum(btcCrash, 28))),
      eth_crash_pct: Math.max(0, Math.min(80, parseNum(ethCrash, 34))),
      crash_speed_steps: Math.max(5, Math.min(80, Math.round(parseNum(crashSpeed, 30)))),
      volatility_pct: Math.max(40, Math.min(380, parseNum(volatility, 185))),
      funding_shock_bps: Math.max(-200, Math.min(200, parseNum(fundingShock, -65))),
      slippage_shock_bps: Math.max(0, Math.min(300, parseNum(slippageShock, 75))),
      calm_steps: Math.max(0, Math.min(25, Math.round(parseNum(calmSteps, 10)))),
      btc_eth_correlation: Math.max(0.4, Math.min(0.99, parseNum(correlation, 0.92))),
      seed: Math.max(1, Math.round(parseNum(seed, 42))),
    });
  };

  return (
    <section
      className={`panel ${highlighted ? 'demo-focus-ring' : ''}`}
      aria-label="Black Swan Stress Engine"
    >
      <div className="panel-header">
        <div className="panel-title-wrap">
          <span className="panel-title">5. Black Swan Stress Engine</span>
          <span className="panel-subtitle">
            Identical market path &amp; starting state · Portfolio A (Uncoordinated) vs Portfolio B (NEMESIS)
          </span>
        </div>
        <div style={{ display: 'flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn btn-xs"
            onClick={() => applyPreset('CONTAGION')}
            disabled={isRunning}
          >
            PRESET: CONTAGION
          </button>
          <button
            type="button"
            className="btn btn-xs"
            onClick={() => applyPreset('FLASH')}
            disabled={isRunning}
          >
            PRESET: FLASH CRASH
          </button>
          <button
            type="button"
            className="btn btn-xs"
            onClick={() => applyPreset('NO_CRASH')}
            disabled={isRunning}
            title="Test 0% crash to verify NEMESIS does not win artificially during calm bull periods"
          >
            PRESET: 0% CRASH (CALM)
          </button>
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
              ? `STEP ${blackSwan.current_step} / ${blackSwan.total_steps}`
              : blackSwan.status}
          </span>
          <button
            type="button"
            className="btn btn-danger"
            disabled={isRunning}
            onClick={handleTrigger}
            style={{ fontWeight: 700, letterSpacing: '0.06em' }}
          >
            {isRunning ? <Loader2 size={13} className="spin" /> : <Flame size={13} />}
            {isRunning ? 'RUNNING...' : 'TRIGGER BLACK SWAN'}
          </button>
        </div>
      </div>

      <div className="panel-body">
        {/* Scenario Stress Controls */}
        <div
          style={{
            background: 'var(--bg-elevated)',
            border: '1px solid var(--border-subtle)',
            padding: '10px',
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(118px, 1fr))',
            gap: '8px',
          }}
        >
          <div>
            <label className="field-label" htmlFor="bs-btc-crash">BTC Crash (%)</label>
            <input
              id="bs-btc-crash"
              type="number"
              className="input"
              min={0}
              max={75}
              step="any"
              value={btcCrash}
              onChange={(e) => setBtcCrash(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="bs-eth-crash">ETH Crash (%)</label>
            <input
              id="bs-eth-crash"
              type="number"
              className="input"
              min={0}
              max={80}
              step="any"
              value={ethCrash}
              onChange={(e) => setEthCrash(e.target.value)}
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
            <label className="field-label" htmlFor="bs-vol">Vol Shock (% Ann.)</label>
            <input
              id="bs-vol"
              type="number"
              className="input"
              min={40}
              max={380}
              step="any"
              value={volatility}
              onChange={(e) => setVolatility(e.target.value)}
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
            <label className="field-label" htmlFor="bs-slip-shock">Slippage + (bps)</label>
            <input
              id="bs-slip-shock"
              type="number"
              className="input"
              min={0}
              max={300}
              step="any"
              value={slippageShock}
              onChange={(e) => setSlippageShock(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="bs-calm">Calm Period (Steps)</label>
            <input
              id="bs-calm"
              type="number"
              className="input"
              min={0}
              max={25}
              step={1}
              value={calmSteps}
              onChange={(e) => setCalmSteps(e.target.value)}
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
            <div style={{ fontWeight: 600 }}>Ready for Twin-Portfolio Stress Scenario</div>
            <div className="text-sec" style={{ fontSize: '12px' }}>
              Configure BTC crash %, ETH crash %, crash speed, volatility shock, funding shock, and slippage increase, then click{' '}
              <strong style={{ color: '#f87171' }}>TRIGGER BLACK SWAN</strong>. Outcomes emerge dynamically from order fills, fees, funding transfers, and execution rules.
            </div>
          </div>
        ) : (
          <>
            {/* Portfolio A vs Portfolio B KPIs + Calm Sacrifice vs Crash Losses Avoided */}
            {unp && prot && (
              <div className="grid-3">
                <div className="alert-box critical">
                  <div className="field-label" style={{ color: '#f87171' }}>
                    Portfolio A: Uncoordinated Execution
                  </div>
                  <div className="mono" style={{ fontSize: '15.5px', fontWeight: 700 }}>
                    {fmtUsd(unp.ending_equity_usd, false, 2)}{' '}
                    <span className={unp.net_pnl_usd >= 0 ? 'text-pos' : 'text-neg'} style={{ fontSize: '12px' }}>
                      ({fmtUsd(unp.net_pnl_usd, true)} / {fmtPct(unp.net_pnl_pct, true)})
                    </span>
                  </div>
                  <div className="mono text-sec" style={{ fontSize: '11px' }}>
                    Calm P&amp;L: <strong className={unp.calm_pnl_usd >= 0 ? 'text-pos' : 'text-neg'}>{fmtUsd(unp.calm_pnl_usd, true, 2)}</strong> · Crash P&amp;L:{' '}
                    <strong className={unp.crash_pnl_usd >= 0 ? 'text-pos' : 'text-neg'}>{fmtUsd(unp.crash_pnl_usd, true, 2)}</strong>
                  </div>
                  <div className="mono text-sec" style={{ fontSize: '11px' }}>
                    Max DD: <strong className="text-neg">{unp.max_drawdown_pct.toFixed(2)}%</strong> · Peak Exp: {fmtUsd(unp.peak_exposure_usd)} ·{' '}
                    {unp.liquidated ? (
                      <strong className="text-neg">LIQUIDATED @ STEP {unp.liquidation_step}</strong>
                    ) : (
                      <span>SOLVENT</span>
                    )}
                  </div>
                  <div className="mono text-muted" style={{ fontSize: '10.5px' }}>
                    Fills: {unp.fills_executed} ({unp.signals_allowed} Allow / {unp.signals_blocked} Bot-Cap) · Fees {fmtUsd(unp.fees_paid_usd, false, 2)} · Slip {fmtUsd(unp.slippage_cost_usd, false, 2)} · Fund {fmtUsd(unp.funding_net_usd, true, 2)}
                  </div>
                </div>

                <div className="alert-box allow">
                  <div className="field-label" style={{ color: '#34d399' }}>
                    Portfolio B: NEMESIS Arbitration
                  </div>
                  <div className="mono" style={{ fontSize: '15.5px', fontWeight: 700 }}>
                    {fmtUsd(prot.ending_equity_usd, false, 2)}{' '}
                    <span className={prot.net_pnl_usd >= 0 ? 'text-pos' : 'text-warn'} style={{ fontSize: '12px' }}>
                      ({fmtUsd(prot.net_pnl_usd, true)} / {fmtPct(prot.net_pnl_pct, true)})
                    </span>
                  </div>
                  <div className="mono text-sec" style={{ fontSize: '11px' }}>
                    Calm P&amp;L: <strong className={prot.calm_pnl_usd >= 0 ? 'text-pos' : 'text-neg'}>{fmtUsd(prot.calm_pnl_usd, true, 2)}</strong> · Crash P&amp;L:{' '}
                    <strong className={prot.crash_pnl_usd >= 0 ? 'text-pos' : 'text-neg'}>{fmtUsd(prot.crash_pnl_usd, true, 2)}</strong>
                  </div>
                  <div className="mono text-sec" style={{ fontSize: '11px' }}>
                    Max DD: <strong className="text-pos">{prot.max_drawdown_pct.toFixed(2)}%</strong> · Peak Exp: {fmtUsd(prot.peak_exposure_usd)} ·{' '}
                    {prot.liquidated ? <strong className="text-neg">LIQUIDATED</strong> : <strong className="text-pos">SOLVENT</strong>}
                  </div>
                  <div className="mono text-muted" style={{ fontSize: '10.5px' }}>
                    Arbitration: {prot.signals_allowed} Allow / {prot.signals_reduced} Red / {prot.signals_delayed} Dly / {prot.signals_blocked} Blk · Fees {fmtUsd(prot.fees_paid_usd, false, 2)} · Slip {fmtUsd(prot.slippage_cost_usd, false, 2)} · Fund {fmtUsd(prot.funding_net_usd, true, 2)}
                  </div>
                </div>

                <div className="alert-box warn">
                  <div className="field-label" style={{ color: '#fbbf24' }}>
                    Calm Trade-Off vs. Crash Protection
                  </div>
                  <div
                    className={`mono ${blackSwan.capital_saved_usd >= 0 ? 'text-pos' : 'text-neg'}`}
                    style={{ fontSize: '15.5px', fontWeight: 700 }}
                  >
                    Net Delta: {fmtUsd(blackSwan.capital_saved_usd, true, 2)}
                  </div>
                  <div className="mono text-sec" style={{ fontSize: '11px' }}>
                    Calm Profit Sacrificed:{' '}
                    <strong className={blackSwan.profit_sacrificed_calm_usd > 0 ? 'text-warn' : 'text-pos'}>
                      {fmtUsd(blackSwan.profit_sacrificed_calm_usd, false, 2)}
                    </strong>
                    <span className="text-muted"> (Port A − Port B in calm)</span>
                  </div>
                  <div className="mono text-sec" style={{ fontSize: '11px' }}>
                    Crash Losses Avoided:{' '}
                    <strong className={blackSwan.losses_avoided_crash_usd >= 0 ? 'text-pos' : 'text-neg'}>
                      {fmtUsd(blackSwan.losses_avoided_crash_usd, true, 2)}
                    </strong>
                    <span className="text-muted"> (Port B − Port A in crash)</span>
                  </div>
                  <div className="mono text-muted" style={{ fontSize: '10.5px' }}>
                    DD Reduction: <strong>{blackSwan.drawdown_reduction_pct.toFixed(2)}%</strong> · Identity: Avoided − Sacrificed = Net Delta
                  </div>
                </div>
              </div>
            )}

            {baseProt && (
              <div className="alert-box allow">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontWeight: 600, color: '#34d399' }}>
                    <ShieldCheck size={14} />
                    Approved Guardrail Replay Lift vs Base NEMESIS ({(blackSwan.active_guardrail_titles ?? []).join(', ')})
                  </div>
                  <span className="mono" style={{ fontSize: '11.5px' }}>
                    Base Port B: <strong>{fmtUsd(baseProt.ending_equity_usd, false, 2)}</strong> ({baseProt.max_drawdown_pct.toFixed(2)}% DD) →{' '}
                    Guarded B+: <strong className="text-pos">{fmtUsd(prot?.ending_equity_usd ?? 0, false, 2)}</strong> ({prot?.max_drawdown_pct.toFixed(2)}% DD) ·{' '}
                    Incremental Lift:{' '}
                    <strong className={(blackSwan.guardrail_delta_usd ?? 0) >= 0 ? 'text-pos' : 'text-neg'}>
                      {fmtUsd(blackSwan.guardrail_delta_usd ?? 0, true, 2)}
                    </strong>{' '}
                    ({(blackSwan.guardrail_drawdown_reduction_pct ?? 0).toFixed(2)}% DD cut)
                  </span>
                </div>
              </div>
            )}

            {/* Market Timeline & Equity Curves (Spacious 2-Col) */}
            <div className="grid-2">
              <div className="subcard" style={{ height: '275px', minWidth: 0 }}>
                <div className="field-label">
                  Market Timeline (BTC &amp; ETH Prices · Calm → Crash)
                </div>
                <ResponsiveContainer width="100%" height="90%">
                  <LineChart data={blackSwan.steps} margin={{ top: 8, right: 8, left: 6, bottom: 4 }}>
                    <CartesianGrid stroke="#1c212c" strokeDasharray="3 3" />
                    <XAxis
                      dataKey="step"
                      stroke="#7e8fa8"
                      fontSize={10.5}
                      tickFormatter={(v: number) => `S${v}`}
                    />
                    <YAxis
                      yAxisId="btc"
                      stroke="#f59e0b"
                      fontSize={10}
                      width={56}
                      domain={['auto', 'auto']}
                      tickFormatter={(v: number) => `$${(v / 1000).toFixed(0)}k`}
                    />
                    <YAxis
                      yAxisId="eth"
                      orientation="right"
                      stroke="#60a5fa"
                      fontSize={10}
                      width={50}
                      domain={['auto', 'auto']}
                      tickFormatter={(v: number) => `$${v.toFixed(0)}`}
                    />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0c0e13',
                        borderColor: '#2c3445',
                        fontSize: '11px',
                        fontFamily: 'JetBrains Mono, monospace',
                      }}
                      labelFormatter={(stepVal) => `Scenario Step S${stepVal}`}
                      formatter={(val: number) => fmtPrice(val)}
                    />
                    <Legend wrapperStyle={{ fontSize: '10.5px' }} />
                    {blackSwan.calm_steps > 0 && (
                      <ReferenceLine
                        yAxisId="btc"
                        x={blackSwan.calm_steps}
                        stroke="#fbbf24"
                        strokeDasharray="3 3"
                        label={{ value: 'CRASH ONSET', position: 'insideTopRight', fill: '#fbbf24', fontSize: 9 }}
                      />
                    )}
                    <Line
                      yAxisId="btc"
                      type="monotone"
                      dataKey="btc_price"
                      name="BTC-PERP [SIM]"
                      stroke="#f59e0b"
                      strokeWidth={2}
                      dot={false}
                      isAnimationActive={false}
                    />
                    <Line
                      yAxisId="eth"
                      type="monotone"
                      dataKey="eth_price"
                      name="ETH-PERP [SIM]"
                      stroke="#60a5fa"
                      strokeWidth={1.8}
                      dot={false}
                      isAnimationActive={false}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>

              <div className="subcard" style={{ height: '275px', minWidth: 0 }}>
                <div className="field-label">
                  Evolving Equity Curves ({baseProt ? 'Port A vs Base B vs Guarded B+' : 'Portfolio A vs Portfolio B'})
                </div>
                <ResponsiveContainer width="100%" height="90%">
                  <LineChart data={blackSwan.steps} margin={{ top: 8, right: 8, left: 6, bottom: 4 }}>
                    <CartesianGrid stroke="#1c212c" strokeDasharray="3 3" />
                    <XAxis
                      dataKey="step"
                      stroke="#7e8fa8"
                      fontSize={10.5}
                      tickFormatter={(v: number) => `S${v}`}
                    />
                    <YAxis
                      stroke="#7e8fa8"
                      fontSize={10.5}
                      width={56}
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
                      labelFormatter={(stepVal) => `Scenario Step S${stepVal}`}
                      formatter={(val: number) => fmtUsd(val, false, 2)}
                    />
                    <Legend wrapperStyle={{ fontSize: '10.5px' }} />
                    {blackSwan.calm_steps > 0 && (
                      <ReferenceLine x={blackSwan.calm_steps} stroke="#fbbf24" strokeDasharray="3 3" />
                    )}
                    <Line
                      type="monotone"
                      dataKey="unprotected_equity"
                      name="Port A (Uncoordinated)"
                      stroke="#ef4444"
                      strokeWidth={2}
                      dot={false}
                      isAnimationActive={false}
                    />
                    {baseProt && (
                      <Line
                        type="monotone"
                        dataKey="baseline_protected_equity"
                        name="Port B (Base NEMESIS)"
                        stroke="#f59e0b"
                        strokeWidth={1.8}
                        strokeDasharray="5 3"
                        dot={false}
                        isAnimationActive={false}
                      />
                    )}
                    <Line
                      type="monotone"
                      dataKey="protected_equity"
                      name={baseProt ? 'Port B+ (Guarded)' : 'Port B (NEMESIS)'}
                      stroke="#10b981"
                      strokeWidth={2.2}
                      dot={false}
                      isAnimationActive={false}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>

            {/* Full-Width Exposure & Drawdown Chart */}
            <div className="subcard" style={{ height: '235px', minWidth: 0 }}>
              <div className="field-label">
                Gross Exposure ($) &amp; Drawdown (%) Evolution
              </div>
              <ResponsiveContainer width="100%" height="90%">
                  <ComposedChart data={blackSwan.steps} margin={{ top: 8, right: 6, left: 6, bottom: 4 }}>
                    <CartesianGrid stroke="#1c212c" strokeDasharray="3 3" />
                    <XAxis
                      dataKey="step"
                      stroke="#7e8fa8"
                      fontSize={10.5}
                      tickFormatter={(v: number) => `S${v}`}
                    />
                    <YAxis
                      yAxisId="exp"
                      stroke="#7e8fa8"
                      fontSize={10.5}
                      width={52}
                      tickFormatter={(v: number) => `$${(v / 1000).toFixed(0)}k`}
                    />
                    <YAxis
                      yAxisId="dd"
                      orientation="right"
                      stroke="#7e8fa8"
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
                      labelFormatter={(stepVal) => `Scenario Step S${stepVal}`}
                    />
                    <Legend wrapperStyle={{ fontSize: '10.5px' }} />
                    {blackSwan.calm_steps > 0 && (
                      <ReferenceLine
                        yAxisId="exp"
                        x={blackSwan.calm_steps}
                        stroke="#fbbf24"
                        strokeDasharray="3 3"
                      />
                    )}
                    <Area
                      yAxisId="exp"
                      type="monotone"
                      dataKey="unprotected_exposure_usd"
                      name="Port A Exp ($)"
                      stroke="#ef4444"
                      fill="rgba(239, 68, 68, 0.14)"
                      isAnimationActive={false}
                    />
                    <Area
                      yAxisId="exp"
                      type="monotone"
                      dataKey="protected_exposure_usd"
                      name={baseProt ? 'Port B+ Exp ($)' : 'Port B Exp ($)'}
                      stroke="#10b981"
                      fill="rgba(16, 185, 129, 0.14)"
                      isAnimationActive={false}
                    />
                    <Line
                      yAxisId="dd"
                      type="monotone"
                      dataKey="unprotected_drawdown_pct"
                      name="Port A DD %"
                      stroke="#f87171"
                      strokeWidth={1.8}
                      strokeDasharray="4 2"
                      dot={false}
                      isAnimationActive={false}
                    />
                    {baseProt && (
                      <Line
                        yAxisId="dd"
                        type="monotone"
                        dataKey="baseline_protected_drawdown_pct"
                        name="Base B DD %"
                        stroke="#60a5fa"
                        strokeWidth={1.5}
                        strokeDasharray="3 2"
                        dot={false}
                        isAnimationActive={false}
                      />
                    )}
                    <Line
                      yAxisId="dd"
                      type="monotone"
                      dataKey="protected_drawdown_pct"
                      name={baseProt ? 'Port B+ DD %' : 'Port B DD %'}
                      stroke="#fbbf24"
                      strokeWidth={1.8}
                      dot={false}
                      isAnimationActive={false}
                    />
                  </ComposedChart>
                </ResponsiveContainer>
            </div>

            {/* Signal Decisions & Order Fills Ledger */}
            <div>
              <div className="field-label" style={{ marginBottom: '5px' }}>
                Signal Decisions &amp; Order Fills (Portfolio A vs Portfolio B)
              </div>
              <div className="table-wrap" style={{ maxHeight: '260px', overflowY: 'auto' }}>
                <table className="term-table">
                  <thead>
                    <tr>
                      <th>Step / Phase</th>
                      <th>Bot &amp; Signal</th>
                      <th className="num-right">Req ($)</th>
                      <th>Port A Decision &amp; Fill</th>
                      <th>Port B Decision &amp; Fill</th>
                      <th>NEMESIS Arbitration Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {blackSwan.decision_comparisons.map((d, i) => (
                      <tr key={`${d.step}_${d.bot_name}_${i}`}>
                        <td className="mono" style={{ whiteSpace: 'nowrap' }}>
                          #{d.step}{' '}
                          <span className={`pill ${d.phase === 'CALM' ? 'pill-info' : d.phase === 'CRASH' ? 'pill-block' : 'pill-warn'}`}>
                            {d.phase}
                          </span>
                        </td>
                        <td>
                          <div style={{ fontWeight: 500 }}>{d.bot_name}</div>
                          <div className="mono text-muted" style={{ fontSize: '10px' }}>
                            {d.action} · {d.asset} {d.direction}
                          </div>
                        </td>
                        <td className="num-right">{fmtUsd(d.requested_usd)}</td>
                        <td className="mono" style={{ fontSize: '11px' }}>
                          <span
                            className={`pill ${
                              d.unprotected_action === 'ALLOW' ? 'pill-allow' : 'pill-block'
                            }`}
                          >
                            {d.unprotected_action} {fmtUsd(d.unprotected_fill_usd)}
                          </span>
                          {d.unprotected_fill_price !== null && (
                            <div className="text-muted" style={{ fontSize: '10px' }}>
                              @ {fmtPrice(d.unprotected_fill_price)} · Fee {fmtUsd(d.unprotected_fee_usd, false, 2)} · Slip {fmtUsd(d.unprotected_slippage_usd, false, 2)}
                            </div>
                          )}
                        </td>
                        <td className="mono" style={{ fontSize: '11px' }}>
                          <span
                            className={`pill ${
                              d.protected_action === 'ALLOW'
                                ? 'pill-allow'
                                : d.protected_action === 'REDUCE' || d.protected_action === 'DELAY'
                                  ? 'pill-reduce'
                                  : 'pill-block'
                            }`}
                          >
                            {d.protected_action} {fmtUsd(d.protected_fill_usd)}
                          </span>
                          {d.protected_fill_price !== null && (
                            <div className="text-muted" style={{ fontSize: '10px' }}>
                              @ {fmtPrice(d.protected_fill_price)} · Fee {fmtUsd(d.protected_fee_usd, false, 2)} · Slip {fmtUsd(d.protected_slippage_usd, false, 2)}
                            </div>
                          )}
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
