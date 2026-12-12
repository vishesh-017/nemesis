import { useEffect, useState } from 'react';
import { Clock, Coins, Loader2 } from 'lucide-react';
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
import type { AssetState, FundingClockState } from '../types/conductor';
import { fmtBps, fmtCountdown, fmtPct, fmtUsd } from '../utils/format';

interface FundingClockProps {
  funding: FundingClockState;
  assets: AssetState[];
  compact?: boolean;
  highlighted?: boolean;
  onUpdateFunding: (patch: {
    interval_seconds?: number;
    countdown_seconds?: number;
    btc_funding_rate_8h_bps?: number;
    eth_funding_rate_8h_bps?: number;
    taker_fee_bps?: number;
  }) => Promise<void>;
  onSettleNow: () => Promise<void>;
}

export function FundingClock({
  funding,
  assets,
  compact = false,
  highlighted = false,
  onUpdateFunding,
  onSettleNow,
}: FundingClockProps) {
  const btc = assets.find((a) => a.symbol === 'BTC-PERP')!;
  const eth = assets.find((a) => a.symbol === 'ETH-PERP')!;

  const [intervalSec, setIntervalSec] = useState(String(funding.interval_seconds));
  const [countdownInput, setCountdownInput] = useState(String(funding.interval_seconds));
  const [btcRate, setBtcRate] = useState(btc.funding_rate_8h_bps.toFixed(2));
  const [ethRate, setEthRate] = useState(eth.funding_rate_8h_bps.toFixed(2));
  const [takerFee, setTakerFee] = useState(btc.taker_fee_bps.toFixed(2));
  const [settling, setSettling] = useState(false);
  const [applying, setApplying] = useState(false);

  useEffect(() => {
    setIntervalSec(String(funding.interval_seconds));
    setCountdownInput(String(funding.interval_seconds));
    setBtcRate(btc.funding_rate_8h_bps.toFixed(2));
    setEthRate(eth.funding_rate_8h_bps.toFixed(2));
    setTakerFee(btc.taker_fee_bps.toFixed(2));
  }, [
    funding.interval_seconds,
    funding.settlement_count,
    btc.funding_rate_8h_bps,
    eth.funding_rate_8h_bps,
    btc.taker_fee_bps,
  ]);

  const progressPct =
    ((funding.interval_seconds - funding.countdown_seconds) /
      Math.max(funding.interval_seconds, 1)) *
    100;

  const costChartData = funding.assets.map((a) => ({
    asset: a.asset,
    'Funding Cost': Math.max(0, -a.estimated_funding_transfer_usd),
    'Funding Rebate': Math.max(0, a.estimated_funding_transfer_usd),
    'Est. Close Fee': a.estimated_close_fee_usd,
    'Est. Slippage': a.estimated_slippage_usd,
  }));

  const snapshotWindowActive = funding.countdown_seconds <= 30;

  return (
    <section
      className={`panel ${highlighted ? 'demo-focus-ring' : ''}`}
      aria-label="Funding Clock"
    >
      <div className="panel-header">
        <div className="panel-title-wrap">
          <span className="panel-title">4. Funding Clock &amp; Cost Model</span>
          <span className="panel-subtitle">
            8-hour funding schedule, fees &amp; dynamic book slippage
          </span>
        </div>
        <span className="pill pill-info">8H FUNDING &amp; COST SCHEDULE</span>
      </div>

      <div className="panel-body">
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '12px',
            background: 'var(--bg-elevated)',
            border: '1px solid var(--border-subtle)',
            padding: '10px 12px',
          }}
        >
          <div>
            <div className="field-label" style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
              <Clock size={11} /> Next Funding Settlement (8h Window)
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
              <div className="mono" style={{ fontSize: '24px', fontWeight: 700, letterSpacing: '0.06em' }}>
                {fmtCountdown(funding.countdown_seconds)}
              </div>
              {snapshotWindowActive && (
                <span className="pill pill-warn" title="Rule 8 weights 100% of funding rate inside <=30s countdown">
                  SNAPSHOT WINDOW (&le;30s · 100% WT)
                </span>
              )}
            </div>
            <div className="meter-track" style={{ width: '210px', marginTop: '4px' }}>
              <div className="meter-fill warn" style={{ width: `${Math.min(100, progressPct)}%` }} />
            </div>
          </div>

          <div className="kpi-grid" style={{ flex: 1, minWidth: '280px' }}>
            <div className="kpi-box">
              <div className="kpi-box-label">Est. Next Transfer</div>
              <div
                className={`kpi-box-val ${
                  funding.net_projected_funding_usd >= 0 ? 'text-pos' : 'text-neg'
                }`}
              >
                {fmtUsd(funding.net_projected_funding_usd, true, 2)}
              </div>
            </div>
            <div className="kpi-box">
              <div className="kpi-box-label">Est. Exit Fees</div>
              <div className="kpi-box-val">{fmtUsd(funding.total_projected_close_fees_usd, false, 2)}</div>
            </div>
            <div className="kpi-box">
              <div className="kpi-box-label">Est. Book Slippage</div>
              <div className="kpi-box-val text-warn">
                {fmtUsd(funding.total_projected_slippage_usd, false, 2)}
              </div>
            </div>
            <div className="kpi-box">
              <div className="kpi-box-label">Realized Friction (Cum.)</div>
              <div className="kpi-box-val" style={{ fontSize: '12px' }}>
                Fund {fmtUsd(funding.total_funding_settled_usd, true, 2)} · Fee{' '}
                {fmtUsd(funding.total_fees_paid_usd, false, 2)}
              </div>
            </div>
          </div>

          <button
            type="button"
            className="btn btn-primary"
            disabled={settling}
            onClick={async () => {
              setSettling(true);
              try {
                await onSettleNow();
              } finally {
                setSettling(false);
              }
            }}
          >
            {settling ? <Loader2 size={12} className="spin" /> : <Coins size={12} />}
            {settling ? 'SETTLING...' : 'SETTLE FUNDING NOW'}
          </button>
        </div>

        {/* Asset Funding & Friction Breakdown Table */}
        <div className="table-wrap">
          {compact ? (
            <table className="term-table">
              <thead>
                <tr>
                  <th>Asset</th>
                  <th className="num-right">Net Notional</th>
                  <th className="num-right">Rate (8h)</th>
                  <th className="num-right">Est. Fund</th>
                  <th className="num-right">Total Friction</th>
                </tr>
              </thead>
              <tbody>
                {funding.assets.map((a) => (
                  <tr key={a.asset}>
                    <td className="mono" style={{ fontWeight: 600 }}>
                      {a.asset}
                    </td>
                    <td className={`num-right ${a.net_notional_usd >= 0 ? 'text-pos' : 'text-neg'}`}>
                      {fmtUsd(a.net_notional_usd, true)}
                    </td>
                    <td className="num-right">{fmtBps(a.simulated_rate_8h_bps, true)}</td>
                    <td
                      className={`num-right ${
                        a.estimated_funding_transfer_usd >= 0 ? 'text-pos' : 'text-neg'
                      }`}
                    >
                      {fmtUsd(a.estimated_funding_transfer_usd, true, 2)}
                    </td>
                    <td className="num-right">{fmtUsd(a.total_projected_friction_usd, false, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <table className="term-table">
              <thead>
                <tr>
                  <th>Asset</th>
                  <th className="num-right">Net Notional</th>
                  <th className="num-right">Rate (8h)</th>
                  <th className="num-right">Ann. APR</th>
                  <th className="num-right">Est. Funding</th>
                  <th className="num-right">Est. Close Fee</th>
                  <th className="num-right">Est. Slippage</th>
                  <th className="num-right">Total Friction</th>
                </tr>
              </thead>
              <tbody>
                {funding.assets.map((a) => (
                  <tr key={a.asset}>
                    <td className="mono" style={{ fontWeight: 600 }}>
                      {a.asset}
                    </td>
                    <td className={`num-right ${a.net_notional_usd >= 0 ? 'text-pos' : 'text-neg'}`}>
                      {fmtUsd(a.net_notional_usd, true)}
                    </td>
                    <td className="num-right">{fmtBps(a.simulated_rate_8h_bps, true)}</td>
                    <td className="num-right">{fmtPct(a.annualized_apr_pct, true, 1)}</td>
                    <td
                      className={`num-right ${
                        a.estimated_funding_transfer_usd >= 0 ? 'text-pos' : 'text-neg'
                      }`}
                    >
                      {fmtUsd(a.estimated_funding_transfer_usd, true, 2)}
                    </td>
                    <td className="num-right">{fmtUsd(a.estimated_close_fee_usd, false, 2)}</td>
                    <td className="num-right text-warn">
                      {fmtUsd(a.estimated_slippage_usd, false, 2)} ({a.estimated_slippage_bps.toFixed(1)} bps)
                    </td>
                    <td className="num-right">{fmtUsd(a.total_projected_friction_usd, false, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        {!compact && (
          <div className="grid-2">
            <div
              style={{
                background: 'var(--bg-elevated)',
                border: '1px solid var(--border-subtle)',
                padding: '10px',
              }}
            >
              <div className="field-label" style={{ marginBottom: '8px' }}>
                Configure Funding Schedule &amp; Rates
              </div>
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(auto-fit, minmax(115px, 1fr))',
                  gap: '8px',
                  alignItems: 'end',
                }}
              >
                <div>
                  <label className="field-label" htmlFor="fund-interval-sec">Cycle Interval (s)</label>
                  <input
                    id="fund-interval-sec"
                    type="number"
                    className="input"
                    min={15}
                    max={28800}
                    step={1}
                    value={intervalSec}
                    onChange={(e) => setIntervalSec(e.target.value)}
                  />
                </div>
                <div>
                  <label className="field-label" htmlFor="fund-countdown-sec">Set Countdown (s)</label>
                  <input
                    id="fund-countdown-sec"
                    type="number"
                    className="input"
                    min={0}
                    max={28800}
                    step={1}
                    value={countdownInput}
                    onChange={(e) => setCountdownInput(e.target.value)}
                  />
                </div>
                <div>
                  <label className="field-label" htmlFor="fund-btc-rate">BTC 8h Rate (bps)</label>
                  <input
                    id="fund-btc-rate"
                    type="number"
                    className="input"
                    step="any"
                    value={btcRate}
                    onChange={(e) => setBtcRate(e.target.value)}
                  />
                </div>
                <div>
                  <label className="field-label" htmlFor="fund-eth-rate">ETH 8h Rate (bps)</label>
                  <input
                    id="fund-eth-rate"
                    type="number"
                    className="input"
                    step="any"
                    value={ethRate}
                    onChange={(e) => setEthRate(e.target.value)}
                  />
                </div>
                <div>
                  <label className="field-label" htmlFor="fund-taker-fee">Taker Fee (bps)</label>
                  <input
                    id="fund-taker-fee"
                    type="number"
                    className="input"
                    step="any"
                    min={0}
                    value={takerFee}
                    onChange={(e) => setTakerFee(e.target.value)}
                  />
                </div>
                <button
                  type="button"
                  className="btn btn-allow"
                  disabled={applying}
                  onClick={async () => {
                    setApplying(true);
                    try {
                      await onUpdateFunding({
                        interval_seconds: Number(intervalSec),
                        countdown_seconds: Number(countdownInput),
                        btc_funding_rate_8h_bps: Number(btcRate),
                        eth_funding_rate_8h_bps: Number(ethRate),
                        taker_fee_bps: Number(takerFee),
                      });
                    } finally {
                      setApplying(false);
                    }
                  }}
                >
                  {applying && <Loader2 size={12} className="spin" />}
                  {applying ? 'SAVING...' : 'APPLY RATES'}
                </button>
              </div>
            </div>

            <div style={{ height: '195px', minWidth: 0 }}>
              <div className="field-label">Projected Execution &amp; Funding Friction Breakdown (USD)</div>
              <ResponsiveContainer width="100%" height="90%">
                <BarChart data={costChartData} margin={{ top: 6, right: 10, left: 10, bottom: 4 }}>
                  <CartesianGrid stroke="#1c212c" strokeDasharray="3 3" />
                  <XAxis dataKey="asset" stroke="#94a3b8" fontSize={11} />
                  <YAxis
                    stroke="#7e8fa8"
                    fontSize={10.5}
                    width={56}
                    tickFormatter={(v: number) => `$${v}`}
                    label={{
                      value: 'USD',
                      angle: -90,
                      position: 'insideLeft',
                      fill: '#7e8fa8',
                      fontSize: 9.5,
                    }}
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
                  <Legend wrapperStyle={{ fontSize: '10.5px' }} />
                  <Bar dataKey="Funding Cost" fill="#ef4444" />
                  <Bar dataKey="Funding Rebate" fill="#10b981" />
                  <Bar dataKey="Est. Close Fee" fill="#60a5fa" />
                  <Bar dataKey="Est. Slippage" fill="#f59e0b" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
