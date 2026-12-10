import { Fragment, useState } from 'react';
import { SlidersHorizontal, Zap } from 'lucide-react';
import type { BotState, BotStatus, Direction } from '../types/conductor';
import { fmtPrice, fmtUsd } from '../utils/format';

interface FleetMonitorProps {
  bots: BotState[];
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
}

export function FleetMonitor({
  bots,
  onUpdateBot,
  onTriggerSignal,
}: FleetMonitorProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState<BotDraft | null>(null);
  const [savingId, setSavingId] = useState<string | null>(null);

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
      });
      setEditingId(null);
      setDraft(null);
    } finally {
      setSavingId(null);
    }
  };

  return (
    <section className="panel" aria-label="Fleet Monitor">
      <div className="panel-header">
        <div className="panel-title-wrap">
          <span className="panel-title">1. Fleet Monitor</span>
          <span className="panel-subtitle">
            4 independent strategies · individual limits vs coordinated portfolio state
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
              <th>Asset</th>
              <th>Dir</th>
              <th className="num-right">Pos Size</th>
              <th className="num-right">Entry Px</th>
              <th className="num-right">Bot Limit</th>
              <th style={{ minWidth: '110px' }}>Bot Util</th>
              <th className="num-right">uPnL</th>
              <th>Freq</th>
              <th>Status</th>
              <th>Arbitration (A/R/D/B)</th>
              <th className="num-right">Actions</th>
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
                  <tr
                    className={isEditing ? 'selected-row' : undefined}
                  >
                    <td>
                      <div style={{ fontWeight: 600 }}>{bot.name}</div>
                      <div className="text-muted" style={{ fontSize: '10.5px' }}>
                        {bot.strategy_type} · Ord {fmtUsd(bot.default_order_size_usd)}
                      </div>
                    </td>
                    <td className="mono">{bot.asset}</td>
                    <td>
                      <button
                        type="button"
                        className={`pill ${bot.direction === 'LONG' ? 'pill-long' : 'pill-short'}`}
                        style={{ cursor: 'pointer' }}
                        title="Click to flip bot direction"
                        onClick={() =>
                          onUpdateBot(bot.bot_id, {
                            direction: bot.direction === 'LONG' ? 'SHORT' : 'LONG',
                          })
                        }
                      >
                        {bot.direction}
                      </button>
                    </td>
                    <td className="num-right">
                      <div>{fmtUsd(bot.position_size_usd)}</div>
                      <div className="text-muted" style={{ fontSize: '10px' }}>
                        {bot.quantity.toFixed(4)}
                      </div>
                    </td>
                    <td className="num-right">{fmtPrice(bot.entry_price)}</td>
                    <td className="num-right">{fmtUsd(bot.risk_limit_usd)}</td>
                    <td>
                      <div
                        className="mono"
                        style={{
                          fontSize: '10.5px',
                          display: 'flex',
                          justifyContent: 'space-between',
                          marginBottom: '3px',
                        }}
                      >
                        <span>{bot.individual_utilization_pct.toFixed(1)}%</span>
                        <span className="text-muted">
                          {bot.individual_utilization_pct < 85 ? 'SAFE' : 'NEAR'}
                        </span>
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
                    <td
                      className={`num-right ${
                        bot.unrealized_pnl_usd >= 0 ? 'text-pos' : 'text-neg'
                      }`}
                    >
                      {fmtUsd(bot.unrealized_pnl_usd, true, 0)}
                    </td>
                    <td className="mono">{bot.signal_frequency_sec}s</td>
                    <td>
                      <select
                        className="select"
                        style={{ width: 'auto', padding: '2px 5px', fontSize: '10.5px' }}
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
                    </td>
                    <td className="mono" style={{ fontSize: '11px' }}>
                      <span className="text-pos">{bot.signals_allowed}</span>/
                      <span className="text-warn">{bot.signals_reduced}</span>/
                      <span className="text-warn">{bot.signals_delayed}</span>/
                      <span className="text-neg">{bot.signals_blocked}</span>
                    </td>
                    <td className="num-right">
                      <div style={{ display: 'inline-flex', gap: '5px' }}>
                        <button
                          type="button"
                          className="btn btn-xs btn-primary"
                          onClick={() => onTriggerSignal(bot.bot_id)}
                          title={`Emit immediate signal from ${bot.name}`}
                        >
                          <Zap size={11} />
                          SIG
                        </button>
                        <button
                          type="button"
                          className="btn btn-xs"
                          onClick={() => openEditor(bot)}
                          title={`Configure ${bot.name}`}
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
                        colSpan={12}
                        style={{
                          background: '#090b10',
                          borderBottom: '1px solid var(--border-strong)',
                          padding: '10px 12px',
                        }}
                      >
                        <div
                          style={{
                            display: 'grid',
                            gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))',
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
