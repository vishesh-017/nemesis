import { useEffect, useState } from 'react';
import { Loader2, Send } from 'lucide-react';
import type {
  ArbitrationDecision,
  BotState,
  DelayedSignalEntry,
  Direction,
  SignalAction,
} from '../types/conductor';
import { fmtShortTime, fmtUsd } from '../utils/format';

interface SignalArbitrationProps {
  bots: BotState[];
  decisions: ArbitrationDecision[];
  delayedQueue: DelayedSignalEntry[];
  compact?: boolean;
  highlighted?: boolean;
  pinnedDecisionId?: string | null;
  onSubmitProbe: (probe: {
    bot_id: string;
    action?: SignalAction;
    direction: Direction;
    requested_notional_usd: number;
    price_offset_pct: number;
    signal_age_sec: number;
    ttl_sec: number;
    expected_edge_bps?: number;
  }) => Promise<ArbitrationDecision | null>;
}

function outcomePillClass(outcome: string): string {
  switch (outcome) {
    case 'ALLOW':
      return 'pill-allow';
    case 'REDUCE':
      return 'pill-reduce';
    case 'DELAY':
      return 'pill-delay';
    case 'BLOCK':
      return 'pill-block';
    default:
      return '';
  }
}

export function SignalArbitration({
  bots,
  decisions,
  delayedQueue,
  compact = false,
  highlighted = false,
  pinnedDecisionId = null,
  onSubmitProbe,
}: SignalArbitrationProps) {
  const [selectedId, setSelectedId] = useState<string | null>(pinnedDecisionId);
  const [botId, setBotId] = useState<string>(bots[0]?.bot_id ?? 'btc_trend_follower');
  const [action, setAction] = useState<SignalAction>('BUY');
  const [direction, setDirection] = useState<Direction>('LONG');
  const [notional, setNotional] = useState('35000');
  const [priceOffset, setPriceOffset] = useState('0.0');
  const [signalAge, setSignalAge] = useState('0.5');
  const [ttlSec, setTtlSec] = useState('20');
  const [edgeBps, setEdgeBps] = useState('24');
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (pinnedDecisionId) {
      setSelectedId(pinnedDecisionId);
    }
  }, [pinnedDecisionId]);

  const selectedDecision =
    decisions.find((d) => d.decision_id === selectedId) ?? decisions[0] ?? null;

  const runProbe = async (overrides?: Partial<{
    bot_id: string;
    action: SignalAction;
    direction: Direction;
    requested_notional_usd: number;
    price_offset_pct: number;
    signal_age_sec: number;
    ttl_sec: number;
    expected_edge_bps: number;
  }>) => {
    setSubmitting(true);
    try {
      const chosenAction = overrides?.action ?? action;
      const chosenDir =
        overrides?.direction ??
        (chosenAction === 'BUY'
          ? 'LONG'
          : chosenAction === 'SELL'
            ? 'SHORT'
            : direction);
      const payload = {
        bot_id: overrides?.bot_id ?? botId,
        action: chosenAction,
        direction: chosenDir,
        requested_notional_usd:
          chosenAction === 'HOLD'
            ? 0
            : (overrides?.requested_notional_usd ?? (Number(notional) || 15000)),
        price_offset_pct: overrides?.price_offset_pct ?? (Number(priceOffset) || 0),
        signal_age_sec: overrides?.signal_age_sec ?? (Number(signalAge) || 0.5),
        ttl_sec: overrides?.ttl_sec ?? (Number(ttlSec) || 20),
        expected_edge_bps: overrides?.expected_edge_bps ?? (Number(edgeBps) || 22),
      };
      const dec = await onSubmitProbe(payload);
      if (dec) setSelectedId(dec.decision_id);
    } finally {
      setSubmitting(false);
    }
  };

  const displayDecisions = compact ? decisions.slice(0, 8) : decisions.slice(0, 20);

  return (
    <section
      className={`panel ${highlighted ? 'demo-focus-ring' : ''}`}
      aria-label="Signal Arbitration"
    >
      <div className="panel-header">
        <div className="panel-title-wrap">
          <span className="panel-title">3. Signal Arbitration Engine</span>
          <span className="panel-subtitle">
            8-rule deterministic gate · ALLOW / REDUCE / DELAY / BLOCK
          </span>
        </div>
        <div style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
          {delayedQueue.length > 0 && (
            <span className="pill pill-delay">{delayedQueue.length} DELAYED QUEUE</span>
          )}
          <span className="pill">{decisions.length} DECISIONS</span>
        </div>
      </div>

      <div className="panel-body">
        {/* Interactive Signal Probe */}
        <div
          style={{
            background: 'var(--bg-elevated)',
            border: '1px solid var(--border-subtle)',
            padding: '10px',
            borderRadius: '2px',
          }}
        >
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              flexWrap: 'wrap',
              gap: '6px',
              marginBottom: '8px',
            }}
          >
            <span className="field-label" style={{ marginBottom: 0 }}>
              Signal Probe &amp; Deterministic Rule Tester
            </span>
            <div style={{ display: 'flex', gap: '5px', flexWrap: 'wrap' }}>
              <button
                type="button"
                className="btn btn-xs btn-allow"
                disabled={submitting}
                onClick={() =>
                  runProbe({
                    bot_id: 'btc_carry_strategy',
                    action: 'SELL',
                    direction: 'SHORT',
                    requested_notional_usd: 10000,
                    price_offset_pct: 0,
                    signal_age_sec: 0.4,
                    ttl_sec: 20,
                    expected_edge_bps: 24,
                  })
                }
              >
                PROBE ALLOW (HEDGE)
              </button>
              <button
                type="button"
                className="btn btn-xs btn-primary"
                disabled={submitting}
                onClick={() =>
                  runProbe({
                    bot_id: 'btc_trend_follower',
                    action: 'BUY',
                    direction: 'LONG',
                    requested_notional_usd: 45000,
                    price_offset_pct: 0,
                    signal_age_sec: 0.5,
                    ttl_sec: 20,
                    expected_edge_bps: 26,
                  })
                }
              >
                PROBE REDUCE
              </button>
              <button
                type="button"
                className="btn btn-xs btn-primary"
                disabled={submitting}
                onClick={() =>
                  runProbe({
                    bot_id: 'btc_carry_strategy',
                    action: 'SELL',
                    direction: 'SHORT',
                    requested_notional_usd: 12000,
                    price_offset_pct: 1.75,
                    signal_age_sec: 0.5,
                    ttl_sec: 15,
                    expected_edge_bps: 28,
                  })
                }
              >
                PROBE DELAY (DEV)
              </button>
              <button
                type="button"
                className="btn btn-xs btn-danger"
                disabled={submitting}
                onClick={() =>
                  runProbe({
                    bot_id: 'btc_dip_buyer',
                    action: 'BUY',
                    direction: 'LONG',
                    requested_notional_usd: 25000,
                    price_offset_pct: 0,
                    signal_age_sec: 22,
                    ttl_sec: 10,
                    expected_edge_bps: 20,
                  })
                }
              >
                PROBE BLOCK (STALE)
              </button>
              <button
                type="button"
                className="btn btn-xs"
                disabled={submitting}
                onClick={() =>
                  runProbe({
                    bot_id: 'btc_dip_buyer',
                    action: 'EXIT',
                    direction: 'SHORT',
                    requested_notional_usd: 20000,
                    price_offset_pct: 0,
                    signal_age_sec: 0.2,
                    ttl_sec: 20,
                    expected_edge_bps: 20,
                  })
                }
              >
                PROBE EXIT
              </button>
              <button
                type="button"
                className="btn btn-xs"
                disabled={submitting}
                onClick={() =>
                  runProbe({
                    bot_id: 'btc_trend_follower',
                    action: 'HOLD',
                    direction: 'LONG',
                    requested_notional_usd: 0,
                    price_offset_pct: 0,
                    signal_age_sec: 0.1,
                    ttl_sec: 20,
                    expected_edge_bps: 20,
                  })
                }
              >
                PROBE HOLD
              </button>
            </div>
          </div>

          <div className={`probe-grid ${compact ? 'compact' : ''}`}>
            <div>
              <label className="field-label" htmlFor="probe-bot">Bot</label>
              <select
                id="probe-bot"
                className="select"
                value={botId}
                onChange={(e) => setBotId(e.target.value)}
              >
                {bots.map((b) => (
                  <option key={b.bot_id} value={b.bot_id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="field-label" htmlFor="probe-action">Action</label>
              <select
                id="probe-action"
                className="select"
                value={action}
                onChange={(e) => {
                  const nextAct = e.target.value as SignalAction;
                  setAction(nextAct);
                  if (nextAct === 'BUY') setDirection('LONG');
                  if (nextAct === 'SELL') setDirection('SHORT');
                }}
              >
                <option value="BUY">BUY</option>
                <option value="SELL">SELL</option>
                <option value="EXIT">EXIT</option>
                <option value="HOLD">HOLD</option>
              </select>
            </div>
            <div>
              <label className="field-label" htmlFor="probe-dir">Dir</label>
              <select
                id="probe-dir"
                className="select"
                value={direction}
                onChange={(e) => setDirection(e.target.value as Direction)}
              >
                <option value="LONG">LONG</option>
                <option value="SHORT">SHORT</option>
              </select>
            </div>
            <div>
              <label className="field-label" htmlFor="probe-notional">Notional ($)</label>
              <input
                id="probe-notional"
                type="number"
                className="input"
                step="any"
                value={notional}
                onChange={(e) => setNotional(e.target.value)}
              />
            </div>
            <div>
              <label className="field-label" htmlFor="probe-dev">Px Dev (%)</label>
              <input
                id="probe-dev"
                type="number"
                className="input"
                step="any"
                value={priceOffset}
                onChange={(e) => setPriceOffset(e.target.value)}
              />
            </div>
            <div>
              <label className="field-label" htmlFor="probe-age">Age (s)</label>
              <input
                id="probe-age"
                type="number"
                className="input"
                step="any"
                value={signalAge}
                onChange={(e) => setSignalAge(e.target.value)}
              />
            </div>
            <div>
              <label className="field-label" htmlFor="probe-ttl">TTL (s)</label>
              <input
                id="probe-ttl"
                type="number"
                className="input"
                step="any"
                value={ttlSec}
                onChange={(e) => setTtlSec(e.target.value)}
              />
            </div>
            <div>
              <label className="field-label" htmlFor="probe-edge">Edge (bps)</label>
              <input
                id="probe-edge"
                type="number"
                className="input"
                step="any"
                value={edgeBps}
                onChange={(e) => setEdgeBps(e.target.value)}
              />
            </div>
            <button
              type="button"
              className="btn btn-primary"
              disabled={submitting}
              onClick={() => runProbe()}
            >
              {submitting ? <Loader2 size={12} className="spin" /> : <Send size={12} />}
              {submitting ? 'EVALUATING...' : 'SUBMIT'}
            </button>
          </div>
        </div>

        {/* Delayed Queue */}
        {delayedQueue.length > 0 && (
          <div className="alert-box warn">
            <div style={{ fontWeight: 600, fontSize: '11.5px', color: '#fbbf24' }}>
              Pending Delayed Signal Queue ({delayedQueue.length})
            </div>
            {delayedQueue.map((item) => (
              <div
                key={item.signal.signal_id}
                className="mono"
                style={{ fontSize: '11px', display: 'flex', justifyContent: 'space-between', gap: '8px' }}
              >
                <span>
                  {item.signal.bot_name} · {item.signal.direction} {fmtUsd(item.signal.requested_notional_usd)}
                </span>
                <span className="text-sec">
                  Retries: {item.retry_count} · {item.delay_reason}
                </span>
              </div>
            ))}
          </div>
        )}

        {/* Decisions Table + Rule Breakdown */}
        <div className={compact ? '' : 'grid-asymmetric'}>
          <div className="table-wrap" style={{ maxHeight: compact ? '250px' : '380px', overflowY: 'auto' }}>
            <table className="term-table">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Bot / Asset</th>
                  <th>Dir</th>
                  <th className="num-right">Req → App</th>
                  <th className="num-right">Cost</th>
                  <th>Outcome</th>
                  <th>Primary Reason</th>
                </tr>
              </thead>
              <tbody>
                {displayDecisions.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="text-muted" style={{ textAlign: 'center', padding: '16px' }}>
                      Awaiting incoming bot signals or manual signal probe...
                    </td>
                  </tr>
                ) : (
                  displayDecisions.map((d) => {
                    const isSel = selectedDecision?.decision_id === d.decision_id;
                    return (
                      <tr
                        key={d.decision_id}
                        className={isSel ? 'selected-row' : undefined}
                        style={{ cursor: 'pointer' }}
                        onClick={() => setSelectedId(d.decision_id)}
                      >
                        <td className="mono text-muted" style={{ fontSize: '11px' }}>
                          {fmtShortTime(d.decided_at)}
                        </td>
                        <td>
                          <div style={{ fontWeight: 500 }}>{d.signal.bot_name}</div>
                          <div className="mono text-muted" style={{ fontSize: '10px' }}>
                            {d.signal.asset} {d.re_evaluated_from_delay ? '· RE-EVAL' : ''}
                          </div>
                        </td>
                        <td>
                          <div style={{ display: 'flex', gap: '4px', alignItems: 'center' }}>
                            <span className="pill pill-info">{d.signal.action}</span>
                            {d.signal.action !== 'HOLD' && (
                              <span className={`pill ${d.signal.direction === 'LONG' ? 'pill-long' : 'pill-short'}`}>
                                {d.signal.direction}
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="num-right">
                          {fmtUsd(d.signal.requested_notional_usd)} →{' '}
                          <strong>{fmtUsd(d.approved_notional_usd)}</strong>
                        </td>
                        <td className="num-right">{d.total_cost_bps.toFixed(1)} bps</td>
                        <td>
                          <span className={`pill ${outcomePillClass(d.outcome)}`}>
                            {d.outcome}
                          </span>
                        </td>
                        <td className="text-sec" style={{ fontSize: '11px', maxWidth: '280px' }}>
                          {d.primary_constraint}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          {selectedDecision && (
            <div
              style={{
                background: '#090b10',
                border: '1px solid var(--border-strong)',
                borderRadius: '2px',
                padding: '10px',
                marginTop: compact ? '10px' : 0,
              }}
            >
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  marginBottom: '8px',
                  gap: '8px',
                }}
              >
                <div>
                  <span className="field-label" style={{ marginBottom: 0 }}>
                    8-Rule Evaluation Inspector
                  </span>
                  <div style={{ fontWeight: 600, fontSize: '12px' }}>
                    {selectedDecision.signal.bot_name} · {selectedDecision.signal.direction}{' '}
                    {fmtUsd(selectedDecision.signal.requested_notional_usd)}
                  </div>
                </div>
                <span className={`pill ${outcomePillClass(selectedDecision.outcome)}`}>
                  {selectedDecision.outcome} ({fmtUsd(selectedDecision.approved_notional_usd)})
                </span>
              </div>

              <div
                className="text-sec"
                style={{
                  fontSize: '11px',
                  padding: '6px 8px',
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border-subtle)',
                  marginBottom: '6px',
                }}
              >
                {selectedDecision.reason}
              </div>

              {selectedDecision.arithmetic_summary && (
                <div
                  className="mono"
                  style={{
                    fontSize: '10.5px',
                    padding: '6px 8px',
                    background: '#080a0f',
                    border: '1px solid var(--border-subtle)',
                    color: '#93c5fd',
                    marginBottom: '6px',
                  }}
                >
                  <strong>Arithmetic:</strong> {selectedDecision.arithmetic_summary}
                </div>
              )}

              {selectedDecision.contributing_positions.length > 0 && (
                <div style={{ marginBottom: '8px' }}>
                  <div className="field-label" style={{ marginBottom: '3px' }}>
                    Contributing Positions at Decision Time
                  </div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px' }}>
                    {selectedDecision.contributing_positions.map((posText, idx) => (
                      <span
                        key={idx}
                        className={`pill ${posText.startsWith('[Unattributed]') ? 'pill-warn' : ''}`}
                      >
                        {posText}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div className="table-wrap">
                <table className="term-table">
                  <thead>
                    <tr>
                      <th>Rule</th>
                      <th>Status</th>
                      <th>Observed</th>
                      <th>Threshold</th>
                      <th>Numerical Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selectedDecision.rule_checks.map((rc) => (
                      <tr key={rc.rule_id}>
                        <td style={{ fontWeight: 500, fontSize: '11px' }}>{rc.label}</td>
                        <td>
                          <span
                            className={`pill ${
                              rc.status === 'PASS'
                                ? 'pill-pass'
                                : rc.status === 'WARN'
                                  ? 'pill-warn'
                                  : 'pill-fail'
                            }`}
                          >
                            {rc.status}
                          </span>
                        </td>
                        <td className="mono" style={{ fontSize: '11px' }}>{rc.actual_value}</td>
                        <td className="mono text-muted" style={{ fontSize: '11px' }}>
                          {rc.threshold_value}
                        </td>
                        <td className="text-sec" style={{ fontSize: '11px' }}>{rc.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
