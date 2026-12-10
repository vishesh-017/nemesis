import { useEffect, useState } from 'react';
import { AlertTriangle, Plus, Trash2 } from 'lucide-react';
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
import type {
  CollisionReport,
  Direction,
  ManualPosition,
  RiskPolicy,
} from '../types/conductor';
import { fmtUsd } from '../utils/format';

interface CollisionEngineProps {
  collision: CollisionReport;
  manualPositions: ManualPosition[];
  policy: RiskPolicy;
  compact?: boolean;
  showExtendedControls?: boolean;
  onAddManual: (req: {
    label: string;
    asset: 'BTC-PERP' | 'ETH-PERP';
    direction: Direction;
    position_size_usd: number;
  }) => Promise<void>;
  onUpdateManual: (
    positionId: string,
    patch: { direction?: Direction; position_size_usd?: number }
  ) => Promise<void>;
  onDeleteManual: (positionId: string) => Promise<void>;
  onUpdatePolicy: (patch: Partial<RiskPolicy>) => Promise<void>;
}

function MeterRow({
  label,
  actualText,
  limitText,
  pct,
}: {
  label: string;
  actualText: string;
  limitText: string;
  pct: number;
}) {
  const cls = pct >= 95 ? 'critical' : pct >= 78 ? 'warn' : '';
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
      <div
        className="mono"
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          fontSize: '11px',
        }}
      >
        <span className="text-sec">{label}</span>
        <span>
          <strong>{actualText}</strong>{' '}
          <span className="text-muted">/ {limitText}</span>{' '}
          <span className={cls === 'critical' ? 'text-neg' : cls === 'warn' ? 'text-warn' : 'text-pos'}>
            ({pct.toFixed(1)}%)
          </span>
        </span>
      </div>
      <div className="meter-track">
        <div className={`meter-fill ${cls}`} style={{ width: `${Math.min(100, pct)}%` }} />
      </div>
    </div>
  );
}

export function CollisionEngine({
  collision,
  manualPositions,
  policy,
  compact = false,
  showExtendedControls = false,
  onAddManual,
  onUpdateManual,
  onDeleteManual,
  onUpdatePolicy,
}: CollisionEngineProps) {
  const [newLabel, setNewLabel] = useState('Desk Discretionary Trade');
  const [newAsset, setNewAsset] = useState<'BTC-PERP' | 'ETH-PERP'>('BTC-PERP');
  const [newDir, setNewDir] = useState<Direction>('LONG');
  const [newSize, setNewSize] = useState('25000');

  const [corrCapInput, setCorrCapInput] = useState(String(policy.max_correlated_directional_usd));
  const [grossCapInput, setGrossCapInput] = useState(String(policy.max_gross_exposure_usd));
  const [btcCapInput, setBtcCapInput] = useState(String(policy.max_net_btc_exposure_usd));
  const [ethCapInput, setEthCapInput] = useState(String(policy.max_net_eth_exposure_usd));
  const [corrCoeffInput, setCorrCoeffInput] = useState(String(policy.btc_eth_correlation));
  const [marginCapInput, setMarginCapInput] = useState(String(policy.max_margin_utilization_pct));

  useEffect(() => {
    setCorrCapInput(String(policy.max_correlated_directional_usd));
    setGrossCapInput(String(policy.max_gross_exposure_usd));
    setBtcCapInput(String(policy.max_net_btc_exposure_usd));
    setEthCapInput(String(policy.max_net_eth_exposure_usd));
    setCorrCoeffInput(String(policy.btc_eth_correlation));
    setMarginCapInput(String(policy.max_margin_utilization_pct));
  }, [
    policy.max_correlated_directional_usd,
    policy.max_gross_exposure_usd,
    policy.max_net_btc_exposure_usd,
    policy.max_net_eth_exposure_usd,
    policy.btc_eth_correlation,
    policy.max_margin_utilization_pct,
  ]);

  const chartData = collision.assets.map((a) => ({
    asset: a.asset,
    'Strategy Long': a.strategy_long_usd,
    'Manual Long (Unattrib.)': a.manual_long_usd,
    'Strategy Short': -a.strategy_short_usd,
    'Manual Short (Unattrib.)': -a.manual_short_usd,
  }));

  return (
    <section className="panel" aria-label="Collision Engine">
      <div className="panel-header">
        <div className="panel-title-wrap">
          <span className="panel-title">2. Collision Engine</span>
          <span className="panel-subtitle">
            Asset &amp; directional aggregation · correlated risk · strategy vs unattributed
          </span>
        </div>
        {collision.illusion_of_safety_detected ? (
          <span className="pill pill-warn">
            ILLUSION OF SAFETY DETECTED (MAX BOT {collision.max_individual_bot_utilization_pct.toFixed(0)}% vs CORR{' '}
            {collision.correlated_cap_utilization_pct.toFixed(0)}%)
          </span>
        ) : (
          <span className="pill pill-allow">EXPOSURE ALIGNED</span>
        )}
      </div>

      <div className="panel-body">
        {collision.illusion_of_safety_detected && (
          <div className="alert-box warn">
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontWeight: 600, color: '#fbbf24' }}>
              <AlertTriangle size={14} />
              Individual Bots Look Safe ({collision.max_individual_bot_utilization_pct.toFixed(1)}% max bot cap) — Combined Correlated Exposure is {collision.correlated_cap_utilization_pct.toFixed(1)}%
            </div>
            <div className="text-sec" style={{ fontSize: '11.5px' }}>
              Strategy-attributed gross ({fmtUsd(collision.strategy_attributed_gross_usd)}) + unattributed manual positions ({fmtUsd(collision.unattributed_manual_gross_usd)}) combine across BTC &amp; ETH (ρ={collision.effective_correlation.toFixed(2)}) into {fmtUsd(collision.correlated_directional_exposure_usd)} directional exposure.
            </div>
          </div>
        )}

        <div className="grid-2">
          <div style={{ display: 'flex', flexDirection: 'column', gap: '9px' }}>
            <MeterRow
              label="Correlated Directional Cluster"
              actualText={fmtUsd(collision.correlated_directional_exposure_usd)}
              limitText={fmtUsd(collision.correlated_cap_usd)}
              pct={collision.correlated_cap_utilization_pct}
            />
            {collision.assets.map((a) => (
              <MeterRow
                key={a.asset}
                label={`${a.asset} Net Exposure (${a.net_exposure_usd >= 0 ? 'LONG' : 'SHORT'})`}
                actualText={fmtUsd(Math.abs(a.net_exposure_usd))}
                limitText={fmtUsd(a.net_cap_usd)}
                pct={a.net_cap_utilization_pct}
              />
            ))}
            <MeterRow
              label="Total Portfolio Gross Exposure"
              actualText={fmtUsd(collision.total_gross_exposure_usd)}
              limitText={fmtUsd(collision.gross_cap_usd)}
              pct={collision.gross_cap_utilization_pct}
            />
            <MeterRow
              label="Initial Margin Utilization"
              actualText={`${collision.margin_utilization_pct.toFixed(1)}%`}
              limitText={`${collision.margin_cap_pct.toFixed(1)}%`}
              pct={(collision.margin_utilization_pct / Math.max(collision.margin_cap_pct, 1)) * 100}
            />
          </div>

          <div style={{ height: '225px', width: '100%', minWidth: 0 }}>
            <div className="field-label" style={{ marginBottom: '4px' }}>
              Strategy-Attributed vs Unattributed Manual Exposure (USD)
            </div>
            <ResponsiveContainer width="100%" height="90%">
              <BarChart data={chartData} margin={{ top: 4, right: 8, left: 6, bottom: 10 }}>
                <CartesianGrid stroke="#1c212c" strokeDasharray="3 3" />
                <XAxis dataKey="asset" stroke="#94a3b8" fontSize={11} height={26} />
                <YAxis
                  stroke="#64748b"
                  fontSize={10.5}
                  width={48}
                  tickFormatter={(v: number) => `$${(v / 1000).toFixed(0)}k`}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#0c0e13',
                    borderColor: '#2c3445',
                    fontSize: '11px',
                    fontFamily: 'JetBrains Mono, monospace',
                  }}
                  formatter={(value: number) => fmtUsd(value, true)}
                />
                <Legend verticalAlign="top" height={34} wrapperStyle={{ fontSize: '10.5px' }} />
                <Bar dataKey="Strategy Long" stackId="a" fill="#10b981" />
                <Bar dataKey="Manual Long (Unattrib.)" stackId="a" fill="#f59e0b" />
                <Bar dataKey="Strategy Short" stackId="a" fill="#ef4444" />
                <Bar dataKey="Manual Short (Unattrib.)" stackId="a" fill="#fb7185" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Asset Exposure Breakdown Table */}
        <div className="table-wrap">
          {compact ? (
            <table className="term-table">
              <thead>
                <tr>
                  <th>Underlying</th>
                  <th className="num-right">Strat Net</th>
                  <th className="num-right">Manual Net</th>
                  <th className="num-right">Total Net</th>
                  <th className="num-right">Cap Util</th>
                </tr>
              </thead>
              <tbody>
                {collision.assets.map((a) => {
                  const stratNet = a.strategy_long_usd - a.strategy_short_usd;
                  const manNet = a.manual_long_usd - a.manual_short_usd;
                  return (
                    <tr key={a.asset}>
                      <td className="mono" style={{ fontWeight: 600 }}>{a.asset}</td>
                      <td className={`num-right ${stratNet >= 0 ? 'text-pos' : 'text-neg'}`}>
                        {fmtUsd(stratNet, true)}
                      </td>
                      <td className="num-right text-warn">{fmtUsd(manNet, true)}</td>
                      <td className={`num-right ${a.net_exposure_usd >= 0 ? 'text-pos' : 'text-neg'}`}>
                        {fmtUsd(a.net_exposure_usd, true)}
                      </td>
                      <td className="num-right">{a.net_cap_utilization_pct.toFixed(1)}%</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          ) : (
            <table className="term-table">
              <thead>
                <tr>
                  <th>Underlying</th>
                  <th className="num-right">Strat Long</th>
                  <th className="num-right">Strat Short</th>
                  <th className="num-right">Manual Long</th>
                  <th className="num-right">Manual Short</th>
                  <th className="num-right">Net Exposure</th>
                  <th className="num-right">Gross</th>
                  <th className="num-right">Cap Util</th>
                </tr>
              </thead>
              <tbody>
                {collision.assets.map((a) => (
                  <tr key={a.asset}>
                    <td className="mono" style={{ fontWeight: 600 }}>{a.asset}</td>
                    <td className="num-right text-pos">{fmtUsd(a.strategy_long_usd)}</td>
                    <td className="num-right text-neg">{fmtUsd(a.strategy_short_usd)}</td>
                    <td className="num-right text-warn">{fmtUsd(a.manual_long_usd)}</td>
                    <td className="num-right text-warn">{fmtUsd(a.manual_short_usd)}</td>
                    <td className={`num-right ${a.net_exposure_usd >= 0 ? 'text-pos' : 'text-neg'}`}>
                      {fmtUsd(a.net_exposure_usd, true)}
                    </td>
                    <td className="num-right">{fmtUsd(a.gross_exposure_usd)}</td>
                    <td className="num-right">{a.net_cap_utilization_pct.toFixed(1)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        {/* Active Risk Warnings with Quantitative Explanations */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
          <div className="field-label">Active Collision &amp; Risk Warnings ({collision.warnings.length})</div>
          {collision.warnings.length === 0 ? (
            <div className="alert-box allow" style={{ fontSize: '11.5px', color: '#34d399' }}>
              No active collision warnings. All correlated, net, gross, and margin caps remain below warning thresholds.
            </div>
          ) : (
            collision.warnings.map((w) => (
              <div
                key={w.warning_id}
                className={`alert-box ${w.severity === 'CRITICAL' ? 'critical' : 'warn'}`}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px' }}>
                  <span style={{ fontWeight: 600, fontSize: '12px', color: w.severity === 'CRITICAL' ? '#f87171' : '#fbbf24' }}>
                    [{w.severity}] {w.title}
                  </span>
                  <span className="pill">{w.category} · {w.utilization_pct.toFixed(1)}%</span>
                </div>
                <div className="text-sec" style={{ fontSize: '11.5px' }}>{w.explanation}</div>
              </div>
            ))
          )}
        </div>

        {/* Unattributed Manual Position Controls */}
        <div style={{ borderTop: '1px solid var(--border-subtle)', paddingTop: '10px' }}>
          <div className="field-label" style={{ marginBottom: '6px' }}>
            Unattributed Manual Positions (Tracked Separately from Strategy Bots)
          </div>
          {manualPositions.length > 0 && (
            <div className="table-wrap" style={{ marginBottom: '8px' }}>
              <table className="term-table">
                <thead>
                  <tr>
                    <th>Label</th>
                    <th>Asset</th>
                    <th>Dir</th>
                    <th className="num-right">Notional</th>
                    <th className="num-right">uPnL</th>
                    <th className="num-right">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {manualPositions.map((m) => (
                    <tr key={m.position_id}>
                      <td>{m.label}</td>
                      <td className="mono">{m.asset}</td>
                      <td>
                        <button
                          type="button"
                          className={`pill ${m.direction === 'LONG' ? 'pill-long' : 'pill-short'}`}
                          style={{ cursor: 'pointer' }}
                          onClick={() =>
                            onUpdateManual(m.position_id, {
                              direction: m.direction === 'LONG' ? 'SHORT' : 'LONG',
                            })
                          }
                        >
                          {m.direction}
                        </button>
                      </td>
                      <td className="num-right">{fmtUsd(m.position_size_usd)}</td>
                      <td className={`num-right ${m.unrealized_pnl_usd >= 0 ? 'text-pos' : 'text-neg'}`}>
                        {fmtUsd(m.unrealized_pnl_usd, true, 0)}
                      </td>
                      <td className="num-right">
                        <div style={{ display: 'inline-flex', gap: '4px' }}>
                          <button
                            type="button"
                            className="btn btn-xs"
                            onClick={() =>
                              onUpdateManual(m.position_id, {
                                position_size_usd: m.position_size_usd + 10000,
                              })
                            }
                          >
                            +$10k
                          </button>
                          <button
                            type="button"
                            className="btn btn-xs btn-danger"
                            onClick={() => onDeleteManual(m.position_id)}
                            title="Close manual position"
                          >
                            <Trash2 size={11} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div
            style={{
              display: 'grid',
              gridTemplateColumns: '1.5fr 1fr 0.9fr 1fr auto',
              gap: '6px',
              alignItems: 'end',
            }}
          >
            <div>
              <label className="field-label" htmlFor="manual-label-input">Manual Desk Label</label>
              <input
                id="manual-label-input"
                className="input"
                value={newLabel}
                onChange={(e) => setNewLabel(e.target.value)}
              />
            </div>
            <div>
              <label className="field-label" htmlFor="manual-asset-select">Asset</label>
              <select
                id="manual-asset-select"
                className="select"
                value={newAsset}
                onChange={(e) => setNewAsset(e.target.value as 'BTC-PERP' | 'ETH-PERP')}
              >
                <option value="BTC-PERP">BTC-PERP</option>
                <option value="ETH-PERP">ETH-PERP</option>
              </select>
            </div>
            <div>
              <label className="field-label" htmlFor="manual-dir-select">Dir</label>
              <select
                id="manual-dir-select"
                className="select"
                value={newDir}
                onChange={(e) => setNewDir(e.target.value as Direction)}
              >
                <option value="LONG">LONG</option>
                <option value="SHORT">SHORT</option>
              </select>
            </div>
            <div>
              <label className="field-label" htmlFor="manual-size-input">Notional ($)</label>
              <input
                id="manual-size-input"
                type="number"
                className="input"
                min={1000}
                step="any"
                value={newSize}
                onChange={(e) => setNewSize(e.target.value)}
              />
            </div>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() =>
                onAddManual({
                  label: newLabel.trim() || 'Manual Position',
                  asset: newAsset,
                  direction: newDir,
                  position_size_usd: Math.max(1000, Number(newSize) || 10000),
                })
              }
            >
              <Plus size={12} />
              ADD MANUAL
            </button>
          </div>
        </div>

        {showExtendedControls && (
          <div style={{ borderTop: '1px solid var(--border-subtle)', paddingTop: '10px' }}>
            <div className="field-label" style={{ marginBottom: '6px' }}>
              Portfolio Risk Caps &amp; Correlation Parameters
            </div>
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))',
                gap: '8px',
                alignItems: 'end',
              }}
            >
              <div>
                <label className="field-label" htmlFor="policy-corr-cap">Correlated Cap ($)</label>
                <input
                  id="policy-corr-cap"
                  type="number"
                  className="input"
                  step="any"
                  value={corrCapInput}
                  onChange={(e) => setCorrCapInput(e.target.value)}
                />
              </div>
              <div>
                <label className="field-label" htmlFor="policy-gross-cap">Gross Cap ($)</label>
                <input
                  id="policy-gross-cap"
                  type="number"
                  className="input"
                  step="any"
                  value={grossCapInput}
                  onChange={(e) => setGrossCapInput(e.target.value)}
                />
              </div>
              <div>
                <label className="field-label" htmlFor="policy-btc-cap">BTC Net Cap ($)</label>
                <input
                  id="policy-btc-cap"
                  type="number"
                  className="input"
                  step="any"
                  value={btcCapInput}
                  onChange={(e) => setBtcCapInput(e.target.value)}
                />
              </div>
              <div>
                <label className="field-label" htmlFor="policy-eth-cap">ETH Net Cap ($)</label>
                <input
                  id="policy-eth-cap"
                  type="number"
                  className="input"
                  step="any"
                  value={ethCapInput}
                  onChange={(e) => setEthCapInput(e.target.value)}
                />
              </div>
              <div>
                <label className="field-label" htmlFor="policy-corr-coeff">BTC/ETH Corr (ρ)</label>
                <input
                  id="policy-corr-coeff"
                  type="number"
                  className="input"
                  step="any"
                  min={-0.99}
                  max={0.99}
                  value={corrCoeffInput}
                  onChange={(e) => setCorrCoeffInput(e.target.value)}
                />
              </div>
              <div>
                <label className="field-label" htmlFor="policy-margin-cap">Max Margin (%)</label>
                <input
                  id="policy-margin-cap"
                  type="number"
                  className="input"
                  step="any"
                  min={20}
                  max={95}
                  value={marginCapInput}
                  onChange={(e) => setMarginCapInput(e.target.value)}
                />
              </div>
              <button
                type="button"
                className="btn btn-allow"
                onClick={() =>
                  onUpdatePolicy({
                    max_correlated_directional_usd: Number(corrCapInput),
                    max_gross_exposure_usd: Number(grossCapInput),
                    max_net_btc_exposure_usd: Number(btcCapInput),
                    max_net_eth_exposure_usd: Number(ethCapInput),
                    btc_eth_correlation: Number(corrCoeffInput),
                    max_margin_utilization_pct: Number(marginCapInput),
                  })
                }
              >
                SAVE POLICY
              </button>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
