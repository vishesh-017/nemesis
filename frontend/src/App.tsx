import { useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { GatewayWorkspace } from './components/GatewayWorkspace';
import { LiveTopBar } from './components/LiveTopBar';
import { StressLabView } from './components/StressLabView';
import { WebhookAndValueView } from './components/WebhookAndValueView';
import { apiRequest, useNemesisSocket } from './hooks/useNemesisSocket';
import type {
  CapitalMode,
  MainTab,
  StressTestResult,
  TerminalStateSnapshot,
  TradeEvaluationResult,
} from './types/nemesis';

export default function App() {
  const { snapshot, wsState, error, setError, refreshState, applySnapshot } =
    useNemesisSocket();
  const [activeTab, setActiveTab] = useState<MainTab>('GATEWAY');
  const [busy, setBusy] = useState<string | null>(null);

  const runAction = async <T,>(label: string, fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(label);
    setError(null);
    try {
      return await fn();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed');
      return undefined;
    } finally {
      setBusy(null);
    }
  };

  if (!snapshot) {
    return (
      <div style={{ minHeight: '100vh', display: 'flex', justifyContent: 'center', alignItems: 'center', padding: '32px' }}>
        <div className="panel" style={{ maxWidth: '460px', width: '100%' }}>
          <div className="panel-header">
            <span className="panel-title">NEMESIS // DELTA RISK GATEWAY</span>
            <span className="pill pill-warn">{wsState}</span>
          </div>
          <div className="panel-body">
            <div className="mono" style={{ fontSize: '12px', marginBottom: '10px' }}>
              {error ? `Connection error: ${error}` : 'Syncing live Delta Exchange tickers, candles, and account state...'}
            </div>
            {error && (
              <button type="button" className="btn btn-xs btn-primary" onClick={refreshState}>
                <RefreshCw size={12} />
                RETRY CONNECTION
              </button>
            )}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div style={{ minHeight: '100vh', display: 'flex', flexDirection: 'column', background: 'var(--bg-void)' }}>
      <LiveTopBar
        snapshot={snapshot}
        wsState={wsState}
        activeTab={activeTab}
        busy={busy}
        onSelectTab={setActiveTab}
        onSyncNow={() =>
          runAction('sync', async () => {
            const next = await apiRequest<TerminalStateSnapshot>('/api/sync', { method: 'POST' });
            applySnapshot(next);
          })
        }
        onReset={() =>
          runAction('reset', async () => {
            const next = await apiRequest<TerminalStateSnapshot>('/api/reset', { method: 'POST' });
            applySnapshot(next);
          })
        }
      />

      {error && (
        <div className="alert-box critical" style={{ margin: '12px 20px 0', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span>{error}</span>
          <button type="button" className="btn btn-xs" onClick={() => setError(null)}>DISMISS</button>
        </div>
      )}

      <main style={{ flex: 1, padding: '16px 20px', maxWidth: '1600px', width: '100%', margin: '0 auto' }}>
        {activeTab === 'GATEWAY' && (
          <GatewayWorkspace
            snapshot={snapshot}
            busy={busy}
            onUpdateCapital={async (mode: CapitalMode, budget?: number) => {
              await runAction('capital', async () => {
                const next = await apiRequest<TerminalStateSnapshot>('/api/capital', {
                  method: 'PATCH',
                  body: JSON.stringify({ capital_mode: mode, allocated_budget_usd: budget }),
                });
                applySnapshot(next);
              });
            }}
            onUpdateLimits={async (patch) => {
              await runAction('limits', async () => {
                const next = await apiRequest<TerminalStateSnapshot>('/api/limits', {
                  method: 'PATCH',
                  body: JSON.stringify(patch),
                });
                applySnapshot(next);
              });
            }}
            onUpdateSlot={async (slotId, patch) => {
              await runAction(`slot_${slotId}`, async () => {
                const next = await apiRequest<TerminalStateSnapshot>(`/api/positions/${slotId}`, {
                  method: 'PATCH',
                  body: JSON.stringify(patch),
                });
                applySnapshot(next);
              });
            }}
            onAddSlot={async (req) => {
              await runAction('add_slot', async () => {
                const next = await apiRequest<TerminalStateSnapshot>('/api/positions', {
                  method: 'POST',
                  body: JSON.stringify(req),
                });
                applySnapshot(next);
              });
            }}
            onDeleteSlot={async (slotId) => {
              await runAction(`del_${slotId}`, async () => {
                const next = await apiRequest<TerminalStateSnapshot>(`/api/positions/${slotId}`, {
                  method: 'DELETE',
                });
                applySnapshot(next);
              });
            }}
            onEvaluate={(req) =>
              runAction('evaluate', async () => {
                const res = await apiRequest<{ evaluation: TradeEvaluationResult; snapshot: TerminalStateSnapshot }>(
                  '/api/evaluate',
                  { method: 'POST', body: JSON.stringify(req) }
                );
                applySnapshot(res.snapshot);
                return res.evaluation;
              })
            }
            onScanBots={async () => {
              await runAction('scan', async () => {
                const res = await apiRequest<{ evaluation: TradeEvaluationResult; snapshot: TerminalStateSnapshot }>(
                  '/api/bots/scan',
                  { method: 'POST' }
                );
                applySnapshot(res.snapshot);
              });
            }}
            onExecute={async (evaluationId, mode, includeHedge) => {
              await runAction('execute', async () => {
                const res = await apiRequest<{ evaluation: TradeEvaluationResult; snapshot: TerminalStateSnapshot }>(
                  `/api/execute/${evaluationId}`,
                  { method: 'POST', body: JSON.stringify({ mode, include_hedge: includeHedge }) }
                );
                applySnapshot(res.snapshot);
              });
            }}
          />
        )}

        {activeTab === 'STRESS' && (
          <StressLabView
            snapshot={snapshot}
            busy={busy}
            onRunStress={(cfg) =>
              runAction('stress', async () => {
                const res = await apiRequest<{ stress_test: StressTestResult; snapshot: TerminalStateSnapshot }>(
                  '/api/stress-test',
                  { method: 'POST', body: JSON.stringify(cfg) }
                );
                applySnapshot(res.snapshot);
                return res.stress_test;
              })
            }
          />
        )}

        {activeTab === 'WEBHOOK_VALUE' && (
          <WebhookAndValueView
            snapshot={snapshot}
            busy={busy}
            onSendWebhook={async (payload) => {
              await runAction('webhook', async () => {
                const res = await apiRequest<{ evaluation: TradeEvaluationResult; snapshot: TerminalStateSnapshot }>(
                  '/api/webhook/signal',
                  { method: 'POST', body: JSON.stringify(payload) }
                );
                applySnapshot(res.snapshot);
                setActiveTab('GATEWAY');
              });
            }}
          />
        )}
      </main>

      <footer className="sim-footer-bar">
        <span>
          <strong className="text-pos">LIVE DELTA EXCHANGE ENGINE</strong> &mdash; {snapshot.delta_base_url} &middot; Live 15m Candles &amp; L2 Orderbook &middot; SQLite Audit
        </span>
        <span className="mono">Last Delta Sync: {snapshot.last_market_sync_iso}</span>
      </footer>
    </div>
  );
}
