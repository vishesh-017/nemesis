import { useEffect, useRef, useState } from 'react';
import { RefreshCw, ShieldAlert } from 'lucide-react';
import { AuditLog } from './components/AuditLog';
import { BlackSwanSimulator } from './components/BlackSwanSimulator';
import { CollisionEngine } from './components/CollisionEngine';
import { FinalComparisonPanel } from './components/FinalComparisonPanel';
import { FleetMonitor } from './components/FleetMonitor';
import { FundingClock } from './components/FundingClock';
import { GuidedDemoBar } from './components/GuidedDemoBar';
import { HeaderBar } from './components/HeaderBar';
import { LiveEventFeed } from './components/LiveEventFeed';
import { LiveTelemetryChart } from './components/LiveTelemetryChart';
import { RedTeamModule } from './components/RedTeamModule';
import { SidebarNav, type TerminalTab } from './components/SidebarNav';
import { SignalArbitration } from './components/SignalArbitration';
import { TelemetryStrip } from './components/TelemetryStrip';
import { apiRequest, useConductorSocket } from './hooks/useConductorSocket';
import type {
  ArbitrationDecision,
  BlackSwanConfig,
  ConductorSnapshot,
  RedTeamConfig,
} from './types/conductor';

function tabForDemoStep(step: number): TerminalTab {
  switch (step) {
    case 1:
    case 2:
      return 'FLEET';
    case 3:
      return 'COLLISION';
    case 4:
      return 'ARBITRATION';
    case 5:
    case 6:
    case 9:
      return 'BLACK_SWAN';
    case 7:
    case 8:
      return 'RED_TEAM';
    case 10:
      return 'AUDIT_LOG';
    default:
      return 'FLEET';
  }
}

export default function App() {
  const { snapshot, wsState, error, setError, refreshState, applySnapshot } =
    useConductorSocket();
  const [activeTab, setActiveTab] = useState<TerminalTab>('FLEET');
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const lastDemoSyncRef = useRef<{ active: boolean; step: number }>({
    active: false,
    step: 1,
  });

  useEffect(() => {
    if (!snapshot?.demo) return;
    const { active, current_step } = snapshot.demo;
    const prev = lastDemoSyncRef.current;
    if (active && (!prev.active || prev.step !== current_step)) {
      setActiveTab(tabForDemoStep(current_step));
    }
    lastDemoSyncRef.current = { active, step: current_step };
  }, [snapshot?.demo?.active, snapshot?.demo?.current_step]);

  const runMutation = async (
    label: string,
    fn: () => Promise<ConductorSnapshot | void>
  ) => {
    setBusyAction(label);
    setError(null);
    try {
      const next = await fn();
      if (next) applySnapshot(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Operation failed');
    } finally {
      setBusyAction(null);
    }
  };

  if (!snapshot) {
    return (
      <div
        className="main-pane"
        style={{ justifyContent: 'center', alignItems: 'center', padding: '40px' }}
      >
        <div className="panel" style={{ maxWidth: '460px', width: '100%' }}>
          <div className="panel-header">
            <span className="panel-title">NEMESIS TERMINAL</span>
            <span className="pill pill-warn">{wsState}</span>
          </div>
          <div className="panel-body">
            <div className="mono" style={{ fontSize: '12px' }}>
              {error
                ? `Connection Error: ${error}`
                : 'Connecting to NEMESIS risk control engine...'}
            </div>
            {error && (
              <button type="button" className="btn btn-xs btn-primary" onClick={refreshState}>
                <RefreshCw size={12} />
                RETRY ENGINE CONNECTION
              </button>
            )}
          </div>
        </div>
      </div>
    );
  }

  const demoActive = snapshot.demo?.active ?? false;
  const demoStep = snapshot.demo?.current_step ?? 1;

  const handleStartOrResetDemo = () =>
    runMutation('demo_reset', async () => {
      const next = await apiRequest<ConductorSnapshot>('/api/demo/reset', {
        method: 'POST',
      });
      setActiveTab('FLEET');
      return next;
    });

  const handleSelectDemoStep = (step: number, execute: boolean) =>
    runMutation(`demo_step_${step}`, async () => {
      const res = await apiRequest<{
        async_started: string | null;
        snapshot: ConductorSnapshot;
      }>(`/api/demo/step/${step}`, {
        method: 'POST',
        body: JSON.stringify({ execute, stream: true }),
      });
      setActiveTab(tabForDemoStep(step));
      return res.snapshot;
    });

  const handleExitDemo = () =>
    runMutation('demo_exit', () =>
      apiRequest<ConductorSnapshot>('/api/demo/exit', { method: 'POST' })
    );

  const handleSwitchMarketFeed = (mode: 'SIMULATED' | 'LIVE_DELTA') =>
    runMutation('market_feed', () =>
      apiRequest<ConductorSnapshot>('/api/market-data/mode', {
        method: 'POST',
        body: JSON.stringify({ mode }),
      })
    );

  const handleSubmitProbe = async (probe: {
    bot_id: string;
    action?: 'BUY' | 'SELL' | 'EXIT' | 'HOLD';
    direction: 'LONG' | 'SHORT';
    requested_notional_usd: number;
    price_offset_pct: number;
    signal_age_sec: number;
    ttl_sec: number;
    expected_edge_bps?: number;
  }): Promise<ArbitrationDecision | null> => {
    setError(null);
    try {
      const res = await apiRequest<{
        decision: ArbitrationDecision;
        snapshot: ConductorSnapshot;
      }>('/api/signals/probe', {
        method: 'POST',
        body: JSON.stringify(probe),
      });
      applySnapshot(res.snapshot);
      return res.decision;
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Signal probe failed');
      return null;
    }
  };

  const renderFundingClock = (highlighted = false, compact = false) => (
    <FundingClock
      funding={snapshot.funding}
      assets={snapshot.assets}
      compact={compact}
      highlighted={highlighted}
      onUpdateFunding={(patch) =>
        runMutation('funding', () =>
          apiRequest<ConductorSnapshot>('/api/funding', {
            method: 'PATCH',
            body: JSON.stringify(patch),
          })
        )
      }
      onSettleNow={() =>
        runMutation('settle', () =>
          apiRequest<ConductorSnapshot>('/api/funding/settle', {
            method: 'POST',
          })
        )
      }
    />
  );

  const renderSignalArbitration = (highlighted = false) => (
    <SignalArbitration
      bots={snapshot.bots}
      decisions={snapshot.recent_decisions}
      delayedQueue={snapshot.delayed_queue}
      highlighted={highlighted}
      pinnedDecisionId={
        demoActive && demoStep === 4
          ? snapshot.demo?.funding_probe_decision_id ?? null
          : null
      }
      onSubmitProbe={handleSubmitProbe}
    />
  );

  return (
    <div className="terminal-shell">
      <SidebarNav
        snapshot={snapshot}
        wsState={wsState}
        activeTab={activeTab}
        busyAction={busyAction}
        demoActive={demoActive}
        demoStep={demoStep}
        mobileOpen={sidebarOpen}
        onCloseMobile={() => setSidebarOpen(false)}
        onSelectTab={setActiveTab}
        onStartOrResetDemo={handleStartOrResetDemo}
        onSelectDemoStep={handleSelectDemoStep}
        onExitDemo={handleExitDemo}
        onTogglePlayback={() =>
          runMutation('playback', () =>
            apiRequest<ConductorSnapshot>('/api/sim/playback', {
              method: 'POST',
              body: JSON.stringify({ running: !snapshot.sim_running }),
            })
          )
        }
        onStepTick={() =>
          runMutation('step', () =>
            apiRequest<ConductorSnapshot>('/api/sim/step', { method: 'POST' })
          )
        }
        onChangeSpeed={(speed) =>
          runMutation('speed', () =>
            apiRequest<ConductorSnapshot>('/api/sim/playback', {
              method: 'POST',
              body: JSON.stringify({ speed }),
            })
          )
        }
        onToggleCrashBrake={() =>
          runMutation('crash_brake', () =>
            apiRequest<ConductorSnapshot>('/api/policy', {
              method: 'PATCH',
              body: JSON.stringify({
                crash_brake_active: !snapshot.policy.crash_brake_active,
              }),
            })
          )
        }
        onReset={() =>
          runMutation('reset', () =>
            apiRequest<ConductorSnapshot>('/api/sim/reset', { method: 'POST' })
          )
        }
        onSwitchMarketFeed={handleSwitchMarketFeed}
      />

      <div className="main-pane">
        <HeaderBar
          snapshot={snapshot}
          wsState={wsState}
          activeTab={activeTab}
          busyAction={busyAction}
          demoActive={demoActive}
          demoStep={demoStep}
          onOpenSidebar={() => setSidebarOpen(true)}
          onStartOrResetDemo={handleStartOrResetDemo}
          onSwitchMarketFeed={handleSwitchMarketFeed}
        />

        <TelemetryStrip snapshot={snapshot} />

        {demoActive && (
          <GuidedDemoBar
            snapshot={snapshot}
            currentStep={demoStep}
            busyAction={busyAction}
            onSelectStep={handleSelectDemoStep}
            onResetDemo={handleStartOrResetDemo}
            onExitDemo={handleExitDemo}
          />
        )}

        {wsState !== 'CONNECTED' && (
          <div
            style={{
              margin: '12px 24px 0',
              padding: '8px 14px',
              borderRadius: '4px',
              background: 'var(--accent-warn-bg)',
              border: '1px solid var(--accent-warn-border)',
              color: '#fcd34d',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: '8px',
              fontSize: '12px',
            }}
          >
            <span className="mono">
              Engine WebSocket stream is {wsState}. Attempting automatic reconnect...
            </span>
            <button type="button" className="btn btn-xs btn-primary" onClick={refreshState}>
              <RefreshCw size={11} />
              SYNC NOW
            </button>
          </div>
        )}

        {error && (
          <div className="error-toast" role="alert">
            <span className="mono">{error}</span>
            <button
              type="button"
              className="btn btn-xs"
              onClick={() => setError(null)}
            >
              DISMISS
            </button>
          </div>
        )}

        {snapshot.policy.crash_brake_active && (
          <div
            style={{
              margin: '12px 24px 0',
              padding: '8px 14px',
              borderRadius: '4px',
              background: 'var(--accent-risk-bg)',
              border: '1px solid var(--accent-risk-border)',
              color: '#fca5a5',
              display: 'flex',
              alignItems: 'center',
              gap: '8px',
              fontSize: '12px',
            }}
          >
            <ShieldAlert size={14} />
            <strong>CRASH BRAKE ENGAGED:</strong> {snapshot.policy.crash_brake_reason}
          </div>
        )}

        <main className="workspace-content">
          {activeTab === 'FLEET' && (
            <>
              <FleetMonitor
                bots={snapshot.bots}
                highlighted={demoActive && (demoStep === 1 || demoStep === 2)}
                onUpdateBot={(botId, patch) =>
                  runMutation(`bot_${botId}`, () =>
                    apiRequest<ConductorSnapshot>(`/api/bots/${botId}`, {
                      method: 'PATCH',
                      body: JSON.stringify(patch),
                    })
                  )
                }
                onTriggerSignal={(botId) =>
                  runMutation(`sig_${botId}`, async () => {
                    const res = await apiRequest<{ snapshot: ConductorSnapshot }>(
                      `/api/bots/${botId}/signal`,
                      { method: 'POST' }
                    );
                    return res.snapshot;
                  })
                }
              />

              <LiveTelemetryChart
                history={snapshot.market_history}
                correlatedCapUsd={snapshot.collision.correlated_cap_usd}
              />
            </>
          )}

          {activeTab === 'COLLISION' && (
            <CollisionEngine
              collision={snapshot.collision}
              manualPositions={snapshot.manual_positions}
              policy={snapshot.policy}
              showExtendedControls
              onAddManual={(req) =>
                runMutation('add_manual', () =>
                  apiRequest<ConductorSnapshot>('/api/manual-positions', {
                    method: 'POST',
                    body: JSON.stringify(req),
                  })
                )
              }
              onUpdateManual={(id, patch) =>
                runMutation('upd_manual', () =>
                  apiRequest<ConductorSnapshot>(`/api/manual-positions/${id}`, {
                    method: 'PATCH',
                    body: JSON.stringify(patch),
                  })
                )
              }
              onDeleteManual={(id) =>
                runMutation('del_manual', () =>
                  apiRequest<ConductorSnapshot>(`/api/manual-positions/${id}`, {
                    method: 'DELETE',
                  })
                )
              }
              onUpdatePolicy={(patch) =>
                runMutation('policy', () =>
                  apiRequest<ConductorSnapshot>('/api/policy', {
                    method: 'PATCH',
                    body: JSON.stringify(patch),
                  })
                )
              }
            />
          )}

          {activeTab === 'ARBITRATION' && (
            <>
              {demoActive && demoStep === 4 && renderFundingClock(true, true)}
              {renderSignalArbitration(demoActive && demoStep === 4)}
              <LiveEventFeed logs={snapshot.audit_logs} />
            </>
          )}

          {activeTab === 'FUNDING' && renderFundingClock(demoActive && demoStep === 4, false)}

          {activeTab === 'BLACK_SWAN' && (
            <BlackSwanSimulator
              blackSwan={snapshot.black_swan}
              highlighted={demoActive && (demoStep === 5 || demoStep === 6 || demoStep === 9)}
              onRunBlackSwan={async (config: BlackSwanConfig) => {
                await runMutation('black_swan', async () => {
                  const res = await apiRequest<{ snapshot: ConductorSnapshot }>(
                    '/api/black-swan/run',
                    {
                      method: 'POST',
                      body: JSON.stringify({ ...config, stream: true }),
                    }
                  );
                  return res.snapshot;
                });
              }}
            />
          )}

          {activeTab === 'RED_TEAM' && (
            <RedTeamModule
              redTeam={snapshot.red_team}
              guardrails={snapshot.guardrails}
              highlighted={demoActive && demoStep === 7}
              focusGovernance={demoActive && demoStep === 8}
              onRunRedTeam={async (config: RedTeamConfig) => {
                await runMutation('red_team', async () => {
                  const res = await apiRequest<{ snapshot: ConductorSnapshot }>(
                    '/api/red-team/run',
                    {
                      method: 'POST',
                      body: JSON.stringify({ ...config, stream: true }),
                    }
                  );
                  return res.snapshot;
                });
              }}
              onReviewGuardrail={(guardrailId, approve) =>
                runMutation(`review_${guardrailId}`, () =>
                  apiRequest<ConductorSnapshot>(
                    `/api/guardrails/${guardrailId}/review`,
                    {
                      method: 'POST',
                      body: JSON.stringify({ approve }),
                    }
                  )
                )
              }
            />
          )}

          {activeTab === 'AUDIT_LOG' && (
            <>
              {(demoStep === 10 ||
                snapshot.black_swan.status === 'COMPLETED' ||
                snapshot.red_team.status === 'COMPLETED') && (
                <FinalComparisonPanel
                  snapshot={snapshot}
                  onJumpToTab={(tab) => setActiveTab(tab)}
                />
              )}
              <AuditLog liveLogs={snapshot.audit_logs} />
            </>
          )}
        </main>

        <footer className="sim-footer-bar" role="status" aria-label="System telemetry status">
          <span>
            <strong className={snapshot.market_data_mode === 'LIVE_DELTA' ? 'text-pos' : 'text-warn'}>
              {snapshot.market_data_mode === 'LIVE_DELTA'
                ? 'DELTA EXCHANGE LIVE FEED'
                : 'SYNTHETIC MARKET FEED'}
            </strong>{' '}
            — Source:{' '}
            {snapshot.market_data_mode === 'LIVE_DELTA'
              ? snapshot.feed_exchange_source ?? 'api.india.delta.exchange'
              : 'Local Synthetic Feed'}{' '}
            · Execution: NEMESIS Risk &amp; Order Engine
          </span>
          <span>
            Clock {snapshot.sim_clock_iso} · Tick #{snapshot.tick_count} · {snapshot.guardrails.filter((g) => g.status === 'ACTIVE').length} Active Guardrail(s)
          </span>
        </footer>
      </div>
    </div>
  );
}
