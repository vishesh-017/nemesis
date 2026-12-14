import { useState } from 'react';
import { Flame, Loader2 } from 'lucide-react';
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { StressTestResult, TerminalStateSnapshot } from '../types/nemesis';
import { fmtPrice, fmtUsd } from '../utils/format';

interface StressLabViewProps {
  snapshot: TerminalStateSnapshot;
  busy: string | null;
  onRunStress: (cfg: {
    btc_drop_pct: number;
    volatility_spike_mult: number;
    correlation_override: number;
    funding_shock_bps: number;
    slippage_shock_bps: number;
    steps: number;
  }) => Promise<StressTestResult | undefined>;
}

export function StressLabView({ snapshot, busy, onRunStress }: StressLabViewProps) {
  const [btcDrop, setBtcDrop] = useState(25);
  const [corrOverride, setCorrOverride] = useState(0.95);
  const [volMult, setVolMult] = useState(2.2);
  const [fundingShock, setFundingShock] = useState(-45);
  const [slipShock, setSlipShock] = useState(40);

  const st = snapshot.stress_test;

  const trigger = (dropVal = btcDrop, corrVal = corrOverride) => {
    onRunStress({
      btc_drop_pct: dropVal,
      volatility_spike_mult: volMult,
      correlation_override: corrVal,
      funding_shock_bps: fundingShock,
      slippage_shock_bps: slipShock,
      steps: 24,
    });
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
      <section className="panel">
        <div className="panel-header">
          <div className="panel-title-wrap">
            <span className="panel-title">Live Portfolio Crash &amp; Correlation Stress Lab</span>
            <span className="panel-subtitle">
              Runs directly on your current active positions ({fmtUsd(snapshot.exposure.gross_exposure_usd)} gross across live Delta marks)
            </span>
          </div>
          <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
            <button
              type="button"
              className="btn btn-xs"
              disabled={busy !== null}
              onClick={() => {
                setBtcDrop(0);
                trigger(0, corrOverride);
              }}
            >
              TEST 0% CALM MARKET
            </button>
            <button
              type="button"
              className="btn btn-xs btn-danger"
              disabled={busy !== null}
              onClick={() => {
                setBtcDrop(30);
                setCorrOverride(0.96);
                trigger(30, 0.96);
              }}
            >
              PRESET: -30% CORRELATED CRASH
            </button>
            <button
              type="button"
              className="btn btn-xs btn-primary"
              disabled={busy !== null}
              onClick={() => trigger()}
            >
              {busy === 'stress' ? <Loader2 size={12} className="spin" /> : <Flame size={12} />}
              RUN LIVE STRESS TEST
            </button>
          </div>
        </div>

        <div className="panel-body">
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))',
              gap: '12px',
              background: 'var(--bg-elevated)',
              padding: '12px',
              borderRadius: '6px',
              border: '1px solid var(--border-subtle)',
            }}
          >
            <div>
              <label className="field-label" htmlFor="st-drop">Market Drop (%): {btcDrop}%</label>
              <input id="st-drop" type="range" min={0} max={60} step={1} value={btcDrop} onChange={(e) => setBtcDrop(Number(e.target.value))} style={{ width: '100%' }} />
            </div>
            <div>
              <label className="field-label" htmlFor="st-corr">Crisis Correlation (ρ): {corrOverride.toFixed(2)}</label>
              <input id="st-corr" type="range" min={0.2} max={0.99} step={0.01} value={corrOverride} onChange={(e) => setCorrOverride(Number(e.target.value))} style={{ width: '100%' }} />
            </div>
            <div>
              <label className="field-label" htmlFor="st-vol">Vol Shock Mult: {volMult.toFixed(1)}x</label>
              <input id="st-vol" type="range" min={1.0} max={4.0} step={0.1} value={volMult} onChange={(e) => setVolMult(Number(e.target.value))} style={{ width: '100%' }} />
            </div>
            <div>
              <label className="field-label" htmlFor="st-fund">Funding Shock (bps): {fundingShock}</label>
              <input id="st-fund" type="range" min={-150} max={150} step={5} value={fundingShock} onChange={(e) => setFundingShock(Number(e.target.value))} style={{ width: '100%' }} />
            </div>
            <div>
              <label className="field-label" htmlFor="st-slip">Book Slippage Spike: +{slipShock} bps</label>
              <input id="st-slip" type="range" min={0} max={200} step={5} value={slipShock} onChange={(e) => setSlipShock(Number(e.target.value))} style={{ width: '100%' }} />
            </div>
          </div>

          {!st ? (
            <div className="alert-box" style={{ textAlign: 'center', padding: '26px', marginTop: '12px' }}>
              <div style={{ fontWeight: 700, marginBottom: '4px' }}>Adjust Shock Sliders &amp; Click RUN LIVE STRESS TEST</div>
              <div className="text-muted" style={{ fontSize: '12px' }}>
                Compares your live Delta positions under Uncoordinated Execution (dip-buying into drawdowns) vs. NEMESIS Crash Brake &amp; Dynamic Beta Hedging.
              </div>
            </div>
          ) : (
            <>
              <div className="grid-3" style={{ marginTop: '12px' }}>
                <div className="alert-box critical">
                  <div className="field-label" style={{ color: '#f87171' }}>Unprotected Fleet Ending Equity</div>
                  <div className="mono" style={{ fontSize: '18px', fontWeight: 700 }}>{fmtUsd(st.unprotected_ending_usd, false, 2)}</div>
                  <div className="text-muted" style={{ fontSize: '11.5px' }}>Max Drawdown: -{st.unprotected_max_dd_pct.toFixed(2)}%</div>
                </div>
                <div className="alert-box allow">
                  <div className="field-label" style={{ color: '#34d399' }}>NEMESIS Guarded Ending Equity</div>
                  <div className="mono" style={{ fontSize: '18px', fontWeight: 700 }}>{fmtUsd(st.protected_ending_usd, false, 2)}</div>
                  <div className="text-muted" style={{ fontSize: '11.5px' }}>Max Drawdown: -{st.protected_max_dd_pct.toFixed(2)}%</div>
                </div>
                <div className="alert-box info">
                  <div className="field-label" style={{ color: '#93c5fd' }}>Capital Preserved &amp; DD Saved</div>
                  <div className={`mono ${st.capital_saved_usd >= 0 ? 'text-pos' : 'text-warn'}`} style={{ fontSize: '18px', fontWeight: 700 }}>
                    {fmtUsd(st.capital_saved_usd, true, 2)}
                  </div>
                  <div className="text-muted" style={{ fontSize: '11.5px' }}>Drawdown Reduction: {st.drawdown_reduced_pct.toFixed(2)}%</div>
                </div>
              </div>

              <div style={{ height: '270px', marginTop: '12px' }}>
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={st.curve} margin={{ top: 8, right: 16, left: 8, bottom: 4 }}>
                    <CartesianGrid stroke="#1c2230" strokeDasharray="3 3" />
                    <XAxis dataKey="step" stroke="#7f91aa" fontSize={11} tickFormatter={(v) => `S${v}`} />
                    <YAxis
                      yAxisId="eq"
                      stroke="#a8b6cb"
                      fontSize={11}
                      tickFormatter={(v) => `$${(v / 1000).toFixed(1)}k`}
                    />
                    <YAxis
                      yAxisId="px"
                      orientation="right"
                      stroke="#f59e0b"
                      fontSize={11}
                      tickFormatter={(v) => `$${(v / 1000).toFixed(1)}k`}
                    />
                    <Tooltip
                      contentStyle={{ background: '#0c0f16', borderColor: '#2c3547', fontSize: '11.5px' }}
                      formatter={(val: number, name: string) =>
                        name === 'BTC Mark' ? fmtPrice(val) : fmtUsd(val, false, 2)
                      }
                    />
                    <Legend wrapperStyle={{ fontSize: '11.5px' }} />
                    <Line yAxisId="eq" type="monotone" dataKey="protected_equity" name="NEMESIS Protected Equity" stroke="#10b981" strokeWidth={2.4} dot={false} isAnimationActive={false} />
                    <Line yAxisId="eq" type="monotone" dataKey="unprotected_equity" name="Uncoordinated Equity" stroke="#ef4444" strokeWidth={2.0} dot={false} isAnimationActive={false} />
                    <Line yAxisId="px" type="monotone" dataKey="btc_price" name="BTC Mark" stroke="#f59e0b" strokeDasharray="4 3" strokeWidth={1.6} dot={false} isAnimationActive={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>

              <div style={{ marginTop: '10px', fontSize: '12px', background: 'var(--bg-elevated)', padding: '10px', borderRadius: '4px' }}>
                <div className="field-label">Risk Engine Actions Triggered During Shock</div>
                {st.actions_taken.map((a, i) => (
                  <div key={i} className="mono" style={{ fontSize: '11.5px', color: '#cbd5e1' }}>
                    &bull; {a}
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      </section>
    </div>
  );
}
