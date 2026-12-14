import { useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Bot,
  CheckCircle2,
  Cpu,
  Loader2,
  Plus,
  Rocket,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  Zap,
} from 'lucide-react';
import { Line, LineChart, ResponsiveContainer, Tooltip, YAxis } from 'recharts';
import type {
  CapitalMode,
  DecisionAction,
  TerminalStateSnapshot,
  TradeEvaluationResult,
} from '../types/nemesis';
import { fmtBps, fmtPrice, fmtUsd } from '../utils/format';

interface GatewayWorkspaceProps {
  snapshot: TerminalStateSnapshot;
  busy: string | null;
  onUpdateCapital: (mode: CapitalMode, budget?: number) => Promise<void>;
  onUpdateLimits: (patch: Record<string, unknown>) => Promise<void>;
  onUpdateSlot: (slotId: string, patch: Record<string, unknown>) => Promise<void>;
  onAddSlot: (req: { name: string; symbol: string; direction: 'LONG' | 'SHORT'; notional_usd: number }) => Promise<void>;
  onDeleteSlot: (slotId: string) => Promise<void>;
  onEvaluate: (req: {
    source: string;
    symbol: string;
    side: 'BUY' | 'SELL';
    requested_usd: number;
    order_type: 'market_order' | 'limit_order';
    expected_edge_bps: number;
    signal_age_sec: number;
    market_stress_multiplier: number;
  }) => Promise<TradeEvaluationResult | undefined>;
  onScanBots: () => Promise<void>;
  onExecute: (evaluationId: string, mode: 'PAPER' | 'LIVE_DELTA', includeHedge: boolean) => Promise<void>;
}

function decisionPillClass(action: DecisionAction): string {
  switch (action) {
    case 'ALLOW':
      return 'pill-allow';
    case 'RESIZE':
    case 'DELAY':
      return 'pill-warn';
    case 'HEDGE':
      return 'pill-info';
    case 'BLOCK':
      return 'pill-block';
  }
}

export function GatewayWorkspace({
  snapshot,
  busy,
  onUpdateCapital,
  onUpdateLimits,
  onUpdateSlot,
  onAddSlot,
  onDeleteSlot,
  onEvaluate,
  onScanBots,
  onExecute,
}: GatewayWorkspaceProps) {
  // Stage 2 Interactive Order Form State
  const [symbol, setSymbol] = useState('BTCUSD');
  const [source, setSource] = useState('Manual Trader Order');
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY');
  const [requestedUsd, setRequestedUsd] = useState(11000);
  const [orderType, setOrderType] = useState<'market_order' | 'limit_order'>('market_order');
  const [expectedEdgeBps, setExpectedEdgeBps] = useState(22);
  const [stressMult, setStressMult] = useState(1.0);

  // Add manual slot inline state
  const [showAddSlot, setShowAddSlot] = useState(false);
  const [newName, setNewName] = useState('New Desk Trade');
  const [newSym, setNewSym] = useState('ETHUSD');
  const [newDir, setNewDir] = useState<'LONG' | 'SHORT'>('LONG');
  const [newUsd, setNewUsd] = useState(4000);

  const exp = snapshot.exposure;
  const ev = snapshot.latest_evaluation;
  const activeTicker = snapshot.tickers.find((t) => t.symbol === symbol) ?? snapshot.tickers[0];
  const sparkData = (activeTicker?.recent_closes ?? []).map((px, i) => ({ idx: i, px }));

  const runEval = () =>
    onEvaluate({
      source,
      symbol,
      side,
      requested_usd: requestedUsd,
      order_type: orderType,
      expected_edge_bps: expectedEdgeBps,
      signal_age_sec: 1.0,
      market_stress_multiplier: stressMult,
    });

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(350px, 430px) minmax(0, 1fr)',
        gap: '16px',
        alignItems: 'start',
      }}
    >
      {/* ==================== STAGE 1: WHAT YOU HOLD & RISK BUDGET ==================== */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
        <section className="panel">
          <div className="panel-header">
            <div className="panel-title-wrap">
              <span className="pill pill-info" style={{ marginRight: '6px' }}>STEP 1</span>
              <span className="panel-title">Trader Fleet &amp; Live Portfolio Exposure</span>
            </div>
            <button
              type="button"
              className={`btn btn-xs ${snapshot.limits.crash_brake_active ? 'btn-danger' : ''}`}
              disabled={busy !== null}
              onClick={() => onUpdateLimits({ crash_brake_active: !snapshot.limits.crash_brake_active })}
            >
              <ShieldAlert size={11} />
              {snapshot.limits.crash_brake_active ? 'BRAKE ON' : 'BRAKE OFF'}
            </button>
          </div>

          <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            {/* Capital Budget Selector */}
            <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)', padding: '9px', borderRadius: '5px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                <span className="field-label" style={{ margin: 0 }}>Account Margin Source</span>
                <span className="mono" style={{ fontSize: '11.5px', fontWeight: 700 }}>
                  Effective: {fmtUsd(exp.effective_capital_usd)}
                </span>
              </div>
              <div style={{ display: 'flex', gap: '6px', marginBottom: '6px' }}>
                <button
                  type="button"
                  className={`btn btn-xs ${snapshot.capital_mode === 'ALLOCATED_BUDGET' ? 'btn-primary' : ''}`}
                  style={{ flex: 1 }}
                  disabled={busy !== null}
                  onClick={() => onUpdateCapital('ALLOCATED_BUDGET', snapshot.allocated_budget_usd)}
                >
                  ALLOCATED BUDGET
                </button>
                <button
                  type="button"
                  className={`btn btn-xs ${snapshot.capital_mode === 'DELTA_WALLET' ? 'btn-allow' : ''}`}
                  style={{ flex: 1 }}
                  disabled={busy !== null}
                  onClick={() => onUpdateCapital('DELTA_WALLET')}
                >
                  REAL DELTA WALLET ({fmtUsd(snapshot.real_wallet_equity_usd, false, 2)})
                </button>
              </div>
              {snapshot.capital_mode === 'ALLOCATED_BUDGET' && (
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <input
                    type="range"
                    min={5000}
                    max={100000}
                    step={2500}
                    value={snapshot.allocated_budget_usd}
                    onChange={(e) => onUpdateCapital('ALLOCATED_BUDGET', Number(e.target.value))}
                    style={{ flex: 1 }}
                  />
                  <span className="mono" style={{ fontSize: '11.5px', width: '66px', textAlign: 'right' }}>
                    {fmtUsd(snapshot.allocated_budget_usd)}
                  </span>
                </div>
              )}
            </div>

            {/* Live Risk Caps & Correlation VaR Meters */}
            <div className="grid-2">
              <div className="kpi-box">
                <div className="kpi-box-label">Empirical Correlated Cluster</div>
                <div className={`kpi-box-val mono ${exp.correlated_utilization_pct >= 90 ? 'text-neg' : exp.correlated_utilization_pct >= 75 ? 'text-warn' : 'text-pos'}`}>
                  {fmtUsd(exp.correlated_cluster_usd)} / {fmtUsd(exp.correlated_cap_usd)}
                </div>
                <div className="meter-track" style={{ marginTop: '4px' }}>
                  <div
                    className={`meter-fill ${exp.correlated_utilization_pct >= 90 ? 'risk' : exp.correlated_utilization_pct >= 75 ? 'warn' : 'allow'}`}
                    style={{ width: `${Math.min(100, exp.correlated_utilization_pct)}%` }}
                  />
                </div>
              </div>

              <div className="kpi-box">
                <div className="kpi-box-label">Margin Util &amp; 24h 95% VaR</div>
                <div className={`kpi-box-val mono ${exp.margin_utilization_pct > snapshot.limits.max_margin_utilization_pct ? 'text-neg' : ''}`}>
                  {exp.margin_utilization_pct.toFixed(1)}% · VaR {fmtUsd(exp.portfolio_var_95_24h_usd)}
                </div>
                <div className="meter-track" style={{ marginTop: '4px' }}>
                  <div
                    className={`meter-fill ${exp.margin_utilization_pct > snapshot.limits.max_margin_utilization_pct ? 'risk' : 'allow'}`}
                    style={{ width: `${Math.min(100, exp.margin_utilization_pct)}%` }}
                  />
                </div>
              </div>
            </div>

            {/* Editable Risk Caps */}
            <div className="grid-2">
              <div>
                <label className="field-label">Cluster Cap ($)</label>
                <input
                  type="number"
                  className="input"
                  step={2000}
                  min={2000}
                  value={snapshot.limits.max_correlated_cluster_usd}
                  onChange={(e) => onUpdateLimits({ max_correlated_cluster_usd: Number(e.target.value) })}
                />
              </div>
              <div>
                <label className="field-label">Vol Hedge Trigger (%)</label>
                <input
                  type="number"
                  className="input"
                  step={5}
                  min={20}
                  value={snapshot.limits.volatility_hedge_trigger_pct}
                  onChange={(e) => onUpdateLimits({ volatility_hedge_trigger_pct: Number(e.target.value) })}
                />
              </div>
            </div>

            {/* Warnings */}
            {exp.warnings.map((w, idx) => (
              <div key={idx} className="alert-box critical" style={{ fontSize: '11.5px', display: 'flex', gap: '7px', alignItems: 'flex-start' }}>
                <AlertTriangle size={14} style={{ flexShrink: 0, marginTop: '2px' }} />
                <span>{w}</span>
              </div>
            ))}

            {/* Active Bots & Manual Positions */}
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '2px' }}>
              <span className="field-label" style={{ margin: 0 }}>
                Active Bots &amp; Desk Positions ({snapshot.positions.length})
              </span>
              <button type="button" className="btn btn-xs" onClick={() => setShowAddSlot((s) => !s)}>
                <Plus size={11} />
                ADD POSITION
              </button>
            </div>

            {showAddSlot && (
              <div className="alert-box info" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '6px' }}>
                <input className="input" placeholder="Name" value={newName} onChange={(e) => setNewName(e.target.value)} />
                <select className="select" value={newSym} onChange={(e) => setNewSym(e.target.value)}>
                  {snapshot.tickers.map((t) => <option key={t.symbol} value={t.symbol}>{t.symbol}</option>)}
                </select>
                <select className="select" value={newDir} onChange={(e) => setNewDir(e.target.value as 'LONG' | 'SHORT')}>
                  <option value="LONG">LONG</option>
                  <option value="SHORT">SHORT</option>
                </select>
                <input type="number" className="input" step={500} value={newUsd} onChange={(e) => setNewUsd(Number(e.target.value))} />
                <button
                  type="button"
                  className="btn btn-xs btn-primary"
                  style={{ gridColumn: '1 / -1' }}
                  onClick={async () => {
                    await onAddSlot({ name: newName, symbol: newSym, direction: newDir, notional_usd: newUsd });
                    setShowAddSlot(false);
                  }}
                >
                  CONFIRM NEW POSITION
                </button>
              </div>
            )}

            <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
              {snapshot.positions.map((pos) => (
                <div
                  key={pos.slot_id}
                  style={{
                    background: 'var(--bg-elevated)',
                    border: '1px solid var(--border-subtle)',
                    borderRadius: '4px',
                    padding: '8px',
                    opacity: pos.status === 'PAUSED' ? 0.55 : 1,
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '5px' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                      <span className={`pill ${pos.source_type === 'BOT' ? 'pill-info' : pos.source_type === 'DELTA_LIVE' ? 'pill-allow' : 'pill-warn'}`}>
                        {pos.source_type}
                      </span>
                      <span style={{ fontWeight: 700, fontSize: '12px' }}>{pos.name}</span>
                    </div>
                    <div style={{ display: 'flex', gap: '4px', alignItems: 'center' }}>
                      <span className="mono text-muted" style={{ fontSize: '10.5px' }}>
                        {pos.individual_utilization_pct.toFixed(0)}% bot cap
                      </span>
                      <button
                        type="button"
                        className="btn btn-xs"
                        onClick={() => onUpdateSlot(pos.slot_id, { status: pos.status === 'ACTIVE' ? 'PAUSED' : 'ACTIVE' })}
                      >
                        {pos.status === 'ACTIVE' ? 'PAUSE' : 'ENABLE'}
                      </button>
                      {pos.source_type !== 'DELTA_LIVE' && (
                        <button type="button" className="btn btn-xs" onClick={() => onDeleteSlot(pos.slot_id)} title="Remove slot">
                          <Trash2 size={11} />
                        </button>
                      )}
                    </div>
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '92px 80px 1fr', gap: '6px', alignItems: 'center' }}>
                    <select
                      className="select"
                      value={pos.symbol}
                      disabled={pos.source_type === 'DELTA_LIVE'}
                      onChange={(e) => onUpdateSlot(pos.slot_id, { symbol: e.target.value })}
                    >
                      {snapshot.tickers.map((t) => <option key={t.symbol} value={t.symbol}>{t.symbol}</option>)}
                    </select>
                    <button
                      type="button"
                      className={`btn btn-xs ${pos.direction === 'LONG' ? 'btn-allow' : 'btn-danger'}`}
                      disabled={pos.source_type === 'DELTA_LIVE'}
                      onClick={() => onUpdateSlot(pos.slot_id, { direction: pos.direction === 'LONG' ? 'SHORT' : 'LONG' })}
                    >
                      {pos.direction}
                    </button>
                    <input
                      type="number"
                      className="input mono"
                      step={500}
                      min={0}
                      disabled={pos.source_type === 'DELTA_LIVE'}
                      value={pos.notional_usd}
                      onChange={(e) => onUpdateSlot(pos.slot_id, { notional_usd: Number(e.target.value) })}
                    />
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>
      </div>

      {/* ==================== STAGES 2 -> 3 -> 4: INTERACTIVE ORDER & AI RISK PIPELINE ==================== */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
        {/* STAGE 2: WHAT TRADER / BOT REQUESTS */}
        <section className="panel">
          <div className="panel-header">
            <div className="panel-title-wrap">
              <span className="pill pill-info" style={{ marginRight: '6px' }}>STEP 2</span>
              <span className="panel-title">Trader Order / Bot Signal Launcher (Live Delta L2 &amp; Candles)</span>
            </div>
            <button
              type="button"
              className="btn btn-xs btn-allow"
              disabled={busy !== null}
              onClick={onScanBots}
              title="Run real RSI-14 & EMA momentum scan on live Delta 15m candles"
            >
              {busy === 'scan' ? <Loader2 size={12} className="spin" /> : <Bot size={12} />}
              AUTO-SCAN LIVE 15M CANDLES
            </button>
          </div>

          <div className="panel-body">
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(162px, 1fr))', gap: '8px', alignItems: 'end' }}>
              <div>
                <label className="field-label">Signal Source</label>
                <select className="select" value={source} onChange={(e) => setSource(e.target.value)}>
                  <option value="Manual Trader Order">Manual Trader Order</option>
                  <option value="BTC Trend Bot">BTC Trend Bot</option>
                  <option value="ETH Volatility Bot">ETH Volatility Bot</option>
                  <option value="TradingView Webhook">TradingView Webhook</option>
                </select>
              </div>
              <div>
                <label className="field-label">Delta Contract</label>
                <select className="select" value={symbol} onChange={(e) => setSymbol(e.target.value)}>
                  {snapshot.tickers.map((t) => (
                    <option key={t.symbol} value={t.symbol}>
                      {t.symbol} ({fmtPrice(t.mark_price)})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="field-label">Side</label>
                <div style={{ display: 'flex', gap: '4px' }}>
                  <button type="button" className={`btn btn-xs ${side === 'BUY' ? 'btn-allow' : ''}`} style={{ flex: 1 }} onClick={() => setSide('BUY')}>BUY</button>
                  <button type="button" className={`btn btn-xs ${side === 'SELL' ? 'btn-danger' : ''}`} style={{ flex: 1 }} onClick={() => setSide('SELL')}>SELL</button>
                </div>
              </div>
              <div>
                <label className="field-label">Order Notional ($)</label>
                <input type="number" className="input mono" min={50} step="any" value={requestedUsd} onChange={(e) => setRequestedUsd(Number(e.target.value))} />
              </div>
              <div>
                <label className="field-label">Type</label>
                <select className="select" value={orderType} onChange={(e) => setOrderType(e.target.value as 'market_order' | 'limit_order')}>
                  <option value="market_order">Market Order</option>
                  <option value="limit_order">Limit Order</option>
                </select>
              </div>
              <div>
                <label className="field-label">Expected Edge (bps)</label>
                <input type="number" className="input mono" min={1} max={300} value={expectedEdgeBps} onChange={(e) => setExpectedEdgeBps(Number(e.target.value))} />
              </div>
            </div>

            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                flexWrap: 'wrap',
                gap: '12px',
                marginTop: '10px',
                paddingTop: '10px',
                borderTop: '1px solid var(--border-subtle)',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flex: 1, minWidth: '250px' }}>
                <div style={{ flex: 1 }}>
                  <label className="field-label" style={{ marginBottom: '2px' }}>
                    Market Stress / Vol Shock Multiplier: <strong className={stressMult > 1.3 ? 'text-warn' : ''}>{stressMult.toFixed(1)}x</strong>
                  </label>
                  <input type="range" min={1.0} max={3.0} step={0.1} value={stressMult} onChange={(e) => setStressMult(Number(e.target.value))} style={{ width: '100%' }} />
                </div>
                {sparkData.length > 2 && activeTicker && (
                  <div style={{ width: '150px', height: '40px' }}>
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={sparkData}>
                        <YAxis domain={['auto', 'auto']} hide />
                        <Tooltip contentStyle={{ background: '#0c0f16', borderColor: '#2c3547', fontSize: '10px' }} formatter={(v: number) => fmtPrice(v)} />
                        <Line type="monotone" dataKey="px" stroke="#10b981" strokeWidth={1.6} dot={false} isAnimationActive={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                )}
              </div>

              <button type="button" className="btn btn-primary" disabled={busy !== null} onClick={runEval}>
                {busy === 'evaluate' ? <Loader2 size={14} className="spin" /> : <Zap size={14} />}
                EVALUATE VIA LIVE DELTA L2 + AI GATE
              </button>
            </div>
          </div>
        </section>

        {/* STAGE 3 & 4: DETECTION, AI DECISION, AND EXECUTION */}
        {!ev ? (
          <section className="panel">
            <div className="panel-body" style={{ textAlign: 'center', padding: '32px 20px' }}>
              <Cpu size={28} style={{ color: '#60a5fa', marginBottom: '8px' }} />
              <div style={{ fontWeight: 700, fontSize: '14px', marginBottom: '4px' }}>
                Ready for Live Pre-Trade Evaluation
              </div>
              <div className="text-muted" style={{ fontSize: '12px', maxWidth: '540px', margin: '0 auto' }}>
                Change any position size, contract, expected edge, or volatility multiplier above and click{' '}
                <strong>EVALUATE VIA LIVE DELTA L2 + AI GATE</strong> (or <strong>AUTO-SCAN LIVE 15M CANDLES</strong>) to inspect live L2 slippage, empirical correlation risk, AI reasoning, and signed Delta API orders.
              </div>
            </div>
          </section>
        ) : (
          <>
            {/* STAGE 3: WHAT NEMESIS DETECTED, DECIDED & WHY */}
            <section className="panel">
              <div className="panel-header">
                <div className="panel-title-wrap">
                  <span className="pill pill-info" style={{ marginRight: '6px' }}>STEP 3</span>
                  <span className="panel-title">Detection, AI Decision &amp; Quantitative Proof</span>
                </div>
                <span className={`pill ${decisionPillClass(ev.action)}`} style={{ fontSize: '12px', padding: '4px 10px' }}>
                  {ev.action}
                </span>
              </div>

              <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                <div className={`alert-box ${ev.action === 'ALLOW' ? 'allow' : ev.action === 'BLOCK' ? 'critical' : ev.action === 'HEDGE' ? 'info' : 'warn'}`}>
                  <div style={{ fontWeight: 800, fontSize: '14px', marginBottom: '4px' }}>{ev.headline}</div>
                  <div style={{ fontSize: '12.5px', lineHeight: 1.45 }}>{ev.ai_reasoning}</div>
                </div>

                {/* Before vs After Impact Strip */}
                <div className="grid-3">
                  <div className="kpi-box">
                    <div className="kpi-box-label">Approved Size (Contracts)</div>
                    <div className="kpi-box-val mono">
                      {ev.requested_contracts} <ArrowRight size={11} style={{ display: 'inline' }} /> <strong>{ev.approved_contracts}</strong>{' '}
                      <span className="text-muted" style={{ fontSize: '11px' }}>({fmtUsd(ev.approved_usd)})</span>
                    </div>
                  </div>
                  <div className="kpi-box">
                    <div className="kpi-box-label">Correlated Exposure (Before &rarr; After)</div>
                    <div className="kpi-box-val mono">
                      {fmtUsd(ev.before_correlated_usd)} &rarr; {fmtUsd(ev.after_correlated_usd)}
                    </div>
                  </div>
                  <div className="kpi-box">
                    <div className="kpi-box-label">24h Portfolio VaR 95% (Before &rarr; After)</div>
                    <div className="kpi-box-val mono">
                      {fmtUsd(ev.before_var_95_usd)} &rarr; {fmtUsd(ev.after_var_95_usd)}
                    </div>
                  </div>
                </div>

                {/* Live Delta L2 Book + 7-Rule Matrix */}
                <div className="grid-2">
                  <div style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)', padding: '9px', borderRadius: '4px' }}>
                    <div className="field-label" style={{ display: 'flex', justifyContent: 'space-between' }}>
                      <span>Live Delta L2 Orderbook ({ev.symbol})</span>
                      <span className="mono text-pos">VWAP {fmtPrice(ev.orderbook.vwap_fill_price)}</span>
                    </div>
                    <div className="mono text-muted" style={{ fontSize: '11px', marginBottom: '6px' }}>
                      Spread {fmtBps(ev.orderbook.spread_bps)} &middot; L2 Slip {fmtBps(ev.slippage_bps)} &middot; Fee {fmtBps(ev.fee_bps)} &middot; Fund {fmtBps(ev.funding_cost_bps, true)}
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px', fontSize: '11px' }}>
                      <div>
                        <div className="text-pos" style={{ fontWeight: 700, marginBottom: '2px' }}>Bids (Depth {fmtUsd(ev.orderbook.top_bid_liquidity_usd)})</div>
                        {(ev.orderbook.bids_preview ?? []).slice(0, 4).map((b, i) => (
                          <div key={i} className="mono" style={{ display: 'flex', justifyContent: 'space-between' }}>
                            <span>{b.price}</span>
                            <span className="text-muted">{b.size}</span>
                          </div>
                        ))}
                      </div>
                      <div>
                        <div className="text-neg" style={{ fontWeight: 700, marginBottom: '2px' }}>Asks (Depth {fmtUsd(ev.orderbook.top_ask_liquidity_usd)})</div>
                        {(ev.orderbook.asks_preview ?? []).slice(0, 4).map((a, i) => (
                          <div key={i} className="mono" style={{ display: 'flex', justifyContent: 'space-between' }}>
                            <span>{a.price}</span>
                            <span className="text-muted">{a.size}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>

                  <div className="table-wrap">
                    <table className="term-table">
                      <thead>
                        <tr>
                          <th>Gate Rule</th>
                          <th>Actual</th>
                          <th>Limit</th>
                          <th>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {ev.rules.map((r) => (
                          <tr key={r.rule_id} title={r.detail}>
                            <td style={{ fontWeight: 600, fontSize: '11.5px' }}>{r.label}</td>
                            <td className="mono" style={{ fontSize: '11px' }}>{r.actual}</td>
                            <td className="mono text-muted" style={{ fontSize: '11px' }}>{r.limit}</td>
                            <td>
                              <span className={`pill ${r.status === 'PASS' ? 'pill-allow' : r.status === 'WARN' ? 'pill-warn' : 'pill-block'}`}>
                                {r.status}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            </section>

            {/* STAGE 4: ACTION TAKEN & SIGNED DELTA API DISPATCH */}
            <section className="panel">
              <div className="panel-header">
                <div className="panel-title-wrap">
                  <span className="pill pill-info" style={{ marginRight: '6px' }}>STEP 4</span>
                  <span className="panel-title">Signed Delta Exchange /v2/orders Action &amp; Execution</span>
                </div>
                <span className="pill">{ev.execution_status}</span>
              </div>

              <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                {ev.hedge_explanation && (
                  <div className="alert-box info" style={{ fontSize: '12px' }}>
                    <Activity size={13} style={{ display: 'inline', marginRight: '6px' }} />
                    <strong>Auto-Hedge Paired:</strong> {ev.hedge_explanation}
                  </div>
                )}

                {ev.signed_primary_order ? (
                  <div className={ev.recommended_hedge_order ? 'grid-2' : undefined} style={{ gap: '10px' }}>
                    <div style={{ background: '#07090e', border: '1px solid var(--border-subtle)', padding: '9px', borderRadius: '4px' }}>
                      <div className="field-label">Primary Signed Order (HMAC-SHA256 Ready)</div>
                      <pre className="mono" style={{ fontSize: '10.5px', color: '#34d399', whiteSpace: 'pre-wrap', margin: '0 0 6px 0' }}>
                        {ev.signed_primary_order.body_json}
                      </pre>
                      <div className="mono text-muted" style={{ fontSize: '10px' }}>
                        api-key: {ev.signed_primary_order.headers_masked['api-key']} | sig: {ev.signed_primary_order.headers_masked.signature}
                      </div>
                    </div>

                    {ev.recommended_hedge_order && (
                      <div style={{ background: '#07090e', border: '1px solid var(--accent-info-border)', padding: '9px', borderRadius: '4px' }}>
                        <div className="field-label" style={{ color: '#93c5fd' }}>Paired Delta Beta Hedge Order ({ev.recommended_hedge_order.symbol})</div>
                        <pre className="mono" style={{ fontSize: '10.5px', color: '#93c5fd', whiteSpace: 'pre-wrap', margin: '0 0 6px 0' }}>
                          {ev.recommended_hedge_order.body_json}
                        </pre>
                        <div className="mono text-muted" style={{ fontSize: '10px' }}>
                          sig: {ev.recommended_hedge_order.headers_masked.signature}
                        </div>
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="alert-box critical" style={{ fontSize: '12px' }}>
                    Order blocked by NEMESIS — zero payload emitted to Delta Exchange matching engine.
                  </div>
                )}

                {ev.approved_contracts > 0 && (
                  <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center' }}>
                    <button
                      type="button"
                      className="btn btn-xs btn-allow"
                      disabled={busy !== null}
                      onClick={() => onExecute(ev.evaluation_id, 'PAPER', false)}
                    >
                      <CheckCircle2 size={12} />
                      EXECUTE APPROVED ORDER (PAPER FILL)
                    </button>
                    {ev.recommended_hedge_order && (
                      <button
                        type="button"
                        className="btn btn-xs btn-primary"
                        disabled={busy !== null}
                        onClick={() => onExecute(ev.evaluation_id, 'PAPER', true)}
                      >
                        <ShieldCheck size={12} />
                        EXECUTE ORDER + PAIR BETA HEDGE
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn btn-xs"
                      style={{ borderColor: '#f59e0b', color: '#fbbf24' }}
                      disabled={busy !== null}
                      onClick={() => onExecute(ev.evaluation_id, 'LIVE_DELTA', Boolean(ev.recommended_hedge_order))}
                      title="Sends real HMAC-SHA256 signed POST /v2/orders to Delta Exchange API"
                    >
                      <Rocket size={12} />
                      DISPATCH LIVE TO DELTA /v2/orders
                    </button>
                  </div>
                )}

                {ev.live_delta_response && (
                  <div style={{ background: '#07090e', border: '1px solid var(--border-strong)', padding: '9px', borderRadius: '4px' }}>
                    <div className="field-label" style={{ color: '#fbbf24' }}>Live Delta Exchange /v2/orders HTTP Response</div>
                    <pre className="mono" style={{ fontSize: '10.5px', color: '#e2e8f0', whiteSpace: 'pre-wrap', margin: 0 }}>
                      {JSON.stringify(ev.live_delta_response, null, 2)}
                    </pre>
                  </div>
                )}
              </div>
            </section>
          </>
        )}
      </div>
    </div>
  );
}
