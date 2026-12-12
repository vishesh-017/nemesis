import { Fragment, useState } from 'react';
import { Loader2, SlidersHorizontal, Zap } from 'lucide-react';
import type {
  BotState,
  BotStatus,
  BotStrategyRules,
  Direction,
  SignalAction,
} from '../types/conductor';
import { fmtPrice, fmtUsd } from '../utils/format';

interface FleetMonitorProps {
  bots: BotState[];
  highlighted?: boolean;
  onUpdateBot: (
    botId: string,
    patch: {
      direction?: Direction;
      position_size_usd?: number;
      entry_price?: number;
      risk_limit_usd?: number;
      status?: BotStatus;
      signal_frequency_sec?: number;
      default_order_size_usd?: number;
      expected_edge_bps?: number;
      rules?: Partial<BotStrategyRules>;
    }
  ) => Promise<void>;
  onTriggerSignal: (botId: string) => Promise<void>;
}

interface BotDraft {
  direction: Direction;
  position_size_usd: string;
  entry_price: string;
  risk_limit_usd: string;
  status: BotStatus;
  signal_frequency_sec: string;
  default_order_size_usd: string;
  expected_edge_bps: string;
  lookback_ticks: string;
  entry_threshold_pct: string;
  carry_funding_threshold_bps: string;
  take_profit_pct: string;
  stop_loss_pct: string;
  exit_on_reversal: boolean;
}

function actionPillClass(action: SignalAction): string {
  switch (action) {
    case 'BUY':
      return 'pill-allow';
    case 'SELL':
      return 'pill-short';
    case 'EXIT':
      return 'pill-warn';
    case 'HOLD':
    default:
      return 'pill-info';
  }
}

export function FleetMonitor({
  bots,
  highlighted = false,
  onUpdateBot,
  onTriggerSignal,
}: FleetMonitorProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState<BotDraft | null>(null);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [triggeringId, setTriggeringId] = useState<string | null>(null);

  const openEditor = (bot: BotState) => {
    if (editingId === bot.bot_id) {
      setEditingId(null);
      setDraft(null);
      return;
    }
    setEditingId(bot.bot_id);
    setDraft({
      direction: bot.direction,
      position_size_usd: String(Math.round(bot.position_size_usd)),
      entry_price: String(bot.entry_price),
      risk_limit_usd: String(Math.round(bot.risk_limit_usd)),
      status: bot.status,
      signal_frequency_sec: String(bot.signal_frequency_sec),
      default_order_size_usd: String(Math.round(bot.default_order_size_usd)),
      expected_edge_bps: String(bot.expected_edge_bps),
      lookback_ticks: String(bot.rules.lookback_ticks),
      entry_threshold_pct: String(bot.rules.entry_threshold_pct),
      carry_funding_threshold_bps: String(bot.rules.carry_funding_threshold_bps),
      take_profit_pct: String(bot.rules.take_profit_pct),
      stop_loss_pct: String(bot.rules.stop_loss_pct),
      exit_on_reversal: bot.rules.exit_on_reversal,
    });
  };

  const saveDraft = async (botId: string) => {
    if (!draft) return;
    setSavingId(botId);
    try {
      await onUpdateBot(botId, {
        direction: draft.direction,
        position_size_usd: Number(draft.position_size_usd),
        entry_price: Number(draft.entry_price),
        risk_limit_usd: Number(draft.risk_limit_usd),
        status: draft.status,
        signal_frequency_sec: Number(draft.signal_frequency_sec),
        default_order_size_usd: Number(draft.default_order_size_usd),
        expected_edge_bps: Number(draft.expected_edge_bps),
        rules: {
          lookback_ticks: Number(draft.lookback_ticks),
          entry_threshold_pct: Number(draft.entry_threshold_pct),
          carry_funding_threshold_bps: Number(draft.carry_funding_threshold_bps),
          take_profit_pct: Number(draft.take_profit_pct),
          stop_loss_pct: Number(draft.stop_loss_pct),
          exit_on_reversal: draft.exit_on_reversal,
        },
      });
      setEditingId(null);
      setDraft(null);
    } finally {
      setSavingId(null);
    }
  };

  return (
    <section
      className={`panel ${highlighted ? 'demo-focus-ring' : ''}`}
      aria-label="Fleet Monitor"
    >
      <div className="panel-header">
        <div className="panel-title-wrap">
          <span className="panel-title">1. Fleet Monitor</span>
          <span className="panel-subtitle">
            Four autonomous strategies generating BUY / SELL / EXIT / HOLD signals routed through NEMESIS
          </span>
        </div>
        <span className="pill">
          {bots.filter((b) => b.status === 'ACTIVE').length} / {bots.length} ACTIVE
        </span>
      </div>

      <div className="table-wrap">
        <table className="term-table">
          <thead>
            <tr>
              <th>Strategy Bot</th>
              <th>Exposure</th>
              <th className="num-right">Entry Price</th>
              <th style={{ minWidth: '145px' }}>Bot Utilization</th>
              <th className="num-right">uPnL / rPnL</th>
              <th>Rule Signal &amp; Tally</th>
              <th>Status · Freq</th>
              <th className="num-right">Controls</th>
            </tr>
          </thead>
          <tbody>
            {bots.map((bot) => {
              const isEditing = editingId === bot.bot_id && draft !== null;
              const utilClass =
                bot.individual_utilization_pct >= 95
                  ? 'critical'
                  : bot.individual_utilization_pct >= 80
                    ? 'warn'
                    : '';

              return (
                <Fragment key={bot.bot_id}>
                  <tr className={isEditing ? 'selected-row' : undefined}>
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '7px' }}>
                        <span style={{ fontWeight: 600 }}>{bot.name}</span>
                        <span className="pill">{bot.asset}</span>
                      </div>
                      <div className="text-muted" style={{ fontSize: '11px', marginTop: '2px' }}>
                        {bot.strategy_type} · Ord {fmtUsd(bot.default_order_size_usd)}
                      </div>
                    </td>
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '7px' }}>
                        <button
                          type="button"
                          className={`pill ${
                            bot.position_size_usd < 1
                              ? ''
                              : bot.direction === 'LONG'
                                ? 'pill-long'
                                : 'pill-short'
                          }`}
                          style={{ cursor: 'pointer' }}
                          title="Click to flip bot direction"
                          onClick={() =>
                            onUpdateBot(bot.bot_id, {
                              direction: bot.direction === 'LONG' ? 'SHORT' : 'LONG',
                            })
                          }
                        >
                          {bot.position_size_usd < 1 ? 'FLAT' : bot.direction}
                        </button>
                        <span className="mono" style={{ fontWeight: 600 }}>
                          {fmtUsd(bot.position_size_usd)}
                        </span>
                      </div>
                      <div className="mono text-muted" style={{ fontSize: '10.5px', marginTop: '2px' }}>
                        {bot.quantity.toFixed(4)} qty
                      </div>
                    </td>
                    <td className="num-right">{fmtPrice(bot.entry_price)}</td>
                    <td>
                      <div
                        className="mono"
                        style={{
                          fontSize: '11px',
                          display: 'flex',
                          justifyContent: 'space-between',
                          marginBottom: '4px',
                        }}
                      >
                        <span>
                          <strong>{bot.individual_utilization_pct.toFixed(1)}%</strong>
                        </span>
                        <span className="text-muted">of {fmtUsd(bot.risk_limit_usd)}</span>
                      </div>
                      <div className="meter-track">
                        <div
                          className={`meter-fill ${utilClass}`}
                          style={{
                            width: `${Math.min(100, bot.individual_utilization_pct)}%`,
                          }}
                        />
                      </div>
                    </td>
                    <td className="num-right">
                      <div
                        style={{ fontWeight: 600 }}
                        className={bot.unrealized_pnl_usd >= 0 ? 'text-pos' : 'text-neg'}
                      >
                        {fmtUsd(bot.unrealized_pnl_usd, true, 0)}
                      </div>
                      <div
                        className={bot.realized_pnl_usd >= 0 ? 'text-pos' : 'text-neg'}
                        style={{ fontSize: '10.5px', opacity: 0.85 }}
                      >
                        rPnL {fmtUsd(bot.realized_pnl_usd, true, 0)}
                      </div>
                    </td>
                    <td style={{ maxWidth: '220px' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
                        <span className={`pill ${actionPillClass(bot.last_signal_action)}`}>
                          {bot.last_signal_action}
                        </span>
                        <span className="mono" style={{ fontSize: '10.5px' }}>
                          <span className="text-pos">{bot.signals_allowed}</span>/
                          <span className="text-warn">{bot.signals_reduced}</span>/
                          <span className="text-warn">{bot.signals_delayed}</span>/
                          <span className="text-neg">{bot.signals_blocked}</span>/
                          <span style={{ color: '#93c5fd' }}>{bot.signals_hold}</span>
                        </span>
                      </div>
                      <div
                        className="text-muted"
                        style={{
                          fontSize: '10.5px',
                          whiteSpace: 'nowrap',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          marginTop: '3px',
                        }}
                        title={bot.last_signal_reason}
                      >
                        {bot.last_signal_reason}
                      </div>
                    </td>
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                        <select
                          id={`bot-status-${bot.bot_id}`}
                          className="select"
                          style={{ width: 'auto', padding: '3px 6px', fontSize: '10.5px' }}
                          value={bot.status}
                          onChange={(e) =>
                            onUpdateBot(bot.bot_id, {
                              status: e.target.value as BotStatus,
                            })
                          }
                          aria-label={`${bot.name} status`}
                        >
                          <option value="ACTIVE">ACTIVE</option>
                          <option value="PAUSED">PAUSED</option>
                          <option value="HALTED">HALTED</option>
                        </select>
                        <span className="mono text-muted" style={{ fontSize: '10.5px' }}>
                          {bot.signal_frequency_sec}s
                        </span>
                      </div>
                    </td>
                    <td className="num-right">
                      <div style={{ display: 'inline-flex', gap: '6px' }}>
                        <button
                          type="button"
                          className="btn btn-xs btn-primary"
                          disabled={triggeringId === bot.bot_id}
                          onClick={async () => {
                            setTriggeringId(bot.bot_id);
                            try {
                              await onTriggerSignal(bot.bot_id);
                            } finally {
                              setTriggeringId(null);
                            }
                          }}
                          title={`Evaluate ${bot.name} rules & submit signal now`}
                        >
                          {triggeringId === bot.bot_id ? (
                            <Loader2 size={11} className="spin" />
                          ) : (
                            <Zap size={11} />
                          )}
                          SIG
                        </button>
                        <button
                          type="button"
                          className="btn btn-xs"
                          onClick={() => openEditor(bot)}
                          title={`Configure ${bot.name} position & strategy rules`}
                        >
                          <SlidersHorizontal size={11} />
                          {isEditing ? 'CLOSE' : 'CFG'}
                        </button>
                      </div>
                    </td>
                  </tr>

                  {isEditing && draft && (
                    <tr key={`${bot.bot_id}_edit`}>
                      <td
                        colSpan={8}
                        style={{
                          background: '#090b10',
                          borderBottom: '1px solid var(--border-strong)',
                          padding: '14px 16px',
                        }}
                      >
                        <div
                          style={{
                            display: 'grid',
                            gridTemplateColumns: 'repeat(auto-fit, minmax(125px, 1fr))',
                            gap: '8px',
                            alignItems: 'end',
                          }}
                        >
                          <div>
                            <label className="field-label" htmlFor={`cfg-dir-${bot.bot_id}`}>Direction</label>
                            <select
                              id={`cfg-dir-${bot.bot_id}`}
                              className="select"
                              value={draft.direction}
                              onChange={(e) =>
                                setDraft({
                                  ...draft,
                                  direction: e.target.value as Direction,
                                })
                              }
                            >
                              <option value="LONG">LONG</option>
                              <option value="SHORT">SHORT</option>
                            </select>
                          </div>
                          <div>
                            <label className="field-label" htmlFor={`cfg-size-${bot.bot_id}`}>Position Size ($)</label>
                            <input
                              id={`cfg-size-${bot.bot_id}`}
                              type="number"
                              className="input"
                              min={0}
                              step="any"
                              value={draft.position_size_usd}
                              onChange={(e) =>
                                setDraft({ ...draft, position_size_usd: e.target.value })
                              }
                            />
                          </div>
                          <div>
                            <label className="field-label" htmlFor={`cfg-entry-${bot.bot_id}`}>Entry Price ($)</label>
                            <input
                              id={`cfg-entry-${bot.bot_id}`}
                              type="number"
                              className="input"
                              min={1}
                              step="any"
                              value={draft.entry_price}
                              onChange={(e) =>
                                setDraft({ ...draft, entry_price: e.target.value })
                              }
                            />
                          </div>
                          <div>
                            <label className="field-label" htmlFor={`cfg-limit-${bot.bot_id}`}>Risk Limit ($)</label>
                            <input
                              id={`cfg-limit-${bot.bot_id}`}
                              type="number"
                              className="input"
                              min={5000}
                              step="any"
                              value={draft.risk_limit_usd}
                              onChange={(e) =>
                                setDraft({ ...draft, risk_limit_usd: e.target.value })
                              }
                            />
                          </div>
                          <div>
                            <label className="field-label" htmlFor={`cfg-freq-${bot.bot_id}`}>Signal Freq (s)</label>
                            <input
                              id={`cfg-freq-${bot.bot_id}`}
                              type="number"
                              className="input"
                              min={2}
                              max={120}
                              step={1}
                              value={draft.signal_frequency_sec}
                              onChange={(e) =>
                                setDraft({
                                  ...draft,
                                  signal_frequency_sec: e.target.value,
                                })
                              }
                            />
                          </div>
                          <div>
                            <label className="field-label" htmlFor={`cfg-ord-${bot.bot_id}`}>Order Size ($)</label>
                            <input
                              id={`cfg-ord-${bot.bot_id}`}
                              type="number"
                              className="input"
                              min={1000}
                              step="any"
                              value={draft.default_order_size_usd}
                              onChange={(e) =>
                                setDraft({
                                  ...draft,
                                  default_order_size_usd: e.target.value,
                                })
                              }
                            />
                          </div>
                          <div>
                            <label className="field-label" htmlFor={`cfg-edge-${bot.bot_id}`}>Expected Edge (bps)</label>
                            <input
                              id={`cfg-edge-${bot.bot_id}`}
                              type="number"
                              className="input"
                              min={1}
                              step="any"
                              value={draft.expected_edge_bps}
                              onChange={(e) =>
                                setDraft({
                                  ...draft,
                                  expected_edge_bps: e.target.value,
                                })
                              }
                            />
                          </div>

                          <div>
                            <label className="field-label" htmlFor={`cfg-lb-${bot.bot_id}`}>Rule Lookback (ticks)</label>
                            <input
                              id={`cfg-lb-${bot.bot_id}`}
                              type="number"
                              className="input"
                              min={2}
                              max={30}
                              step={1}
                              value={draft.lookback_ticks}
                              onChange={(e) =>
                                setDraft({ ...draft, lookback_ticks: e.target.value })
                              }
                            />
                          </div>
                          <div>
                            <label className="field-label" htmlFor={`cfg-ent-${bot.bot_id}`}>Entry Trigger (%)</label>
                            <input
                              id={`cfg-ent-${bot.bot_id}`}
                              type="number"
                              className="input"
                              min={0.01}
                              max={10}
                              step="any"
                              value={draft.entry_threshold_pct}
                              onChange={(e) =>
                                setDraft({ ...draft, entry_threshold_pct: e.target.value })
                              }
                            />
                          </div>
                          <div>
                            <label className="field-label" htmlFor={`cfg-carry-${bot.bot_id}`}>Carry Trigger (bps)</label>
                            <input
                              id={`cfg-carry-${bot.bot_id}`}
                              type="number"
                              className="input"
                              min={0}
                              max={50}
                              step="any"
                              value={draft.carry_funding_threshold_bps}
                              onChange={(e) =>
                                setDraft({
                                  ...draft,
                                  carry_funding_threshold_bps: e.target.value,
                                })
                              }
                            />
                          </div>
                          <div>
                            <label className="field-label" htmlFor={`cfg-tp-${bot.bot_id}`}>Take Profit (%)</label>
                            <input
                              id={`cfg-tp-${bot.bot_id}`}
                              type="number"
                              className="input"
                              min={0.1}
                              max={50}
                              step="any"
                              value={draft.take_profit_pct}
                              onChange={(e) =>
                                setDraft({ ...draft, take_profit_pct: e.target.value })
                              }
                            />
                          </div>
                          <div>
                            <label className="field-label" htmlFor={`cfg-sl-${bot.bot_id}`}>Stop Loss (%)</label>
                            <input
                              id={`cfg-sl-${bot.bot_id}`}
                              type="number"
                              className="input"
                              min={0.1}
                              max={50}
                              step="any"
                              value={draft.stop_loss_pct}
                              onChange={(e) =>
                                setDraft({ ...draft, stop_loss_pct: e.target.value })
                              }
                            />
                          </div>
                          <div>
                            <label className="field-label" htmlFor={`cfg-rev-${bot.bot_id}`}>Exit on Reversal</label>
                            <select
                              id={`cfg-rev-${bot.bot_id}`}
                              className="select"
                              value={draft.exit_on_reversal ? 'YES' : 'NO'}
                              onChange={(e) =>
                                setDraft({
                                  ...draft,
                                  exit_on_reversal: e.target.value === 'YES',
                                })
                              }
                            >
                              <option value="YES">YES</option>
                              <option value="NO">NO</option>
                            </select>
                          </div>

                          <div style={{ display: 'flex', gap: '6px' }}>
                            <button
                              type="button"
                              className="btn btn-allow"
                              disabled={savingId === bot.bot_id}
                              onClick={() => saveDraft(bot.bot_id)}
                            >
                              APPLY
                            </button>
                            <button
                              type="button"
                              className="btn"
                              onClick={() => {
                                setEditingId(null);
                                setDraft(null);
                              }}
                            >
                              CANCEL
                            </button>
                          </div>
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
