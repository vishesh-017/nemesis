import { useState } from 'react';
import { Radio } from 'lucide-react';
import type { AuditLogEntry } from '../types/conductor';

interface LiveEventFeedProps {
  logs: AuditLogEntry[];
}

type FeedFilter = 'ALL' | 'DECISIONS' | 'FILLS' | 'HOLDS' | 'RISK';

function badgeClass(category: string, severity: string): string {
  if (category === 'ARBITRATION_ALLOW' || category === 'SIMULATED_FILL') return 'pill-allow';
  if (category === 'ARBITRATION_REDUCE' || category === 'ARBITRATION_DELAY') return 'pill-warn';
  if (category === 'ARBITRATION_BLOCK' || category === 'CRASH_BRAKE_TRIGGERED') return 'pill-block';
  if (category === 'ARBITRATION_HOLD') return 'pill-info';
  if (severity === 'CRITICAL') return 'pill-critical';
  if (severity === 'WARN') return 'pill-warn';
  return 'pill-info';
}

function shortTag(category: string): string {
  switch (category) {
    case 'SIGNAL_RECEIVED':
      return 'SIGNAL';
    case 'ARBITRATION_ALLOW':
      return 'ALLOW';
    case 'ARBITRATION_REDUCE':
      return 'REDUCE';
    case 'ARBITRATION_DELAY':
      return 'DELAY';
    case 'ARBITRATION_BLOCK':
      return 'BLOCK';
    case 'ARBITRATION_HOLD':
      return 'HOLD';
    case 'SIMULATED_FILL':
      return 'FILL';
    case 'RISK_WARNING':
      return 'RISK';
    case 'FUNDING_SETTLEMENT':
      return 'FUNDING';
    case 'CRASH_BRAKE_TRIGGERED':
      return 'BRAKE';
    case 'SIM_PLAYBACK':
      return 'CLOCK';
    default:
      return category;
  }
}

export function LiveEventFeed({ logs }: LiveEventFeedProps) {
  const [filter, setFilter] = useState<FeedFilter>('ALL');

  const visible = logs
    .filter((l) => {
      if (filter === 'DECISIONS') {
        return l.category.startsWith('ARBITRATION_');
      }
      if (filter === 'FILLS') {
        return l.category === 'SIMULATED_FILL' || l.category === 'FUNDING_SETTLEMENT';
      }
      if (filter === 'HOLDS') {
        return l.category === 'ARBITRATION_HOLD';
      }
      if (filter === 'RISK') {
        return (
          l.severity === 'WARN' ||
          l.severity === 'CRITICAL' ||
          l.category === 'RISK_WARNING' ||
          l.category === 'CRASH_BRAKE_TRIGGERED'
        );
      }
      return true;
    })
    .slice(0, 35);

  return (
    <section className="panel" aria-label="Live Event Feed">
      <div className="panel-header">
        <div className="panel-title-wrap">
          <Radio size={13} className="text-pos" />
          <span className="panel-title">Live Event Feed</span>
          <span className="panel-subtitle">
            Real-time WebSocket stream with engine clock timestamps &amp; decision explanations
          </span>
        </div>
        <div style={{ display: 'flex', gap: '4px', flexWrap: 'wrap' }}>
          {(['ALL', 'DECISIONS', 'FILLS', 'HOLDS', 'RISK'] as FeedFilter[]).map((f) => (
            <button
              key={f}
              type="button"
              className={`btn btn-xs ${filter === f ? 'btn-primary' : ''}`}
              onClick={() => setFilter(f)}
            >
              {f}
            </button>
          ))}
        </div>
      </div>

      <div className="table-wrap" style={{ maxHeight: '280px', overflowY: 'auto' }}>
        <table className="term-table">
          <thead>
            <tr>
              <th>Clock</th>
              <th>Event</th>
              <th>Source / Asset</th>
              <th>Summary &amp; Decision Explanation</th>
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 ? (
              <tr>
                <td colSpan={4} className="text-muted" style={{ textAlign: 'center', padding: '16px' }}>
                  No matching portfolio events yet.
                </td>
              </tr>
            ) : (
              visible.map((log) => {
                const simClock =
                  typeof log.metadata?.sim_clock === 'string'
                    ? log.metadata.sim_clock
                    : log.iso_time.slice(11, 19);
                const simTick =
                  typeof log.metadata?.sim_tick === 'number'
                    ? `T${log.metadata.sim_tick}`
                    : '';
                return (
                  <tr key={log.log_id}>
                    <td className="mono text-muted" style={{ fontSize: '10.5px', whiteSpace: 'nowrap' }}>
                      <div>{simClock}</div>
                      {simTick && <div style={{ fontSize: '9.5px' }}>{simTick}</div>}
                    </td>
                    <td>
                      <span className={`pill ${badgeClass(log.category, log.severity)}`}>
                        {shortTag(log.category)}
                      </span>
                    </td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      <div style={{ fontWeight: 500, fontSize: '11.5px' }}>{log.source}</div>
                      <div className="mono text-muted" style={{ fontSize: '10px' }}>
                        {log.asset}
                      </div>
                    </td>
                    <td>
                      <div style={{ fontWeight: 500, fontSize: '11.5px' }}>{log.summary}</div>
                      <div className="text-sec" style={{ fontSize: '11px' }}>
                        {log.reason}
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
