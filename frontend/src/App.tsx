import { useState } from 'react';
import {
  Activity,
  Clock,
  Cpu,
  Flame,
  Layers,
  ScrollText,
  ShieldAlert,
} from 'lucide-react';
import { AuditLog } from './components/AuditLog';
import { BlackSwanSimulator } from './components/BlackSwanSimulator';
import { CollisionEngine } from './components/CollisionEngine';
import { FleetMonitor } from './components/FleetMonitor';
import { FundingClock } from './components/FundingClock';
import { HeaderBar } from './components/HeaderBar';
import { LiveTelemetryChart } from './components/LiveTelemetryChart';
import { RedTeamModule } from './components/RedTeamModule';
import { SignalArbitration } from './components/SignalArbitration';
import { TelemetryStrip } from './components/TelemetryStrip';
import { apiRequest, useConductorSocket } from './hooks/useConductorSocket';
import type {
  ArbitrationDecision,
  BlackSwanConfig,
  ConductorSnapshot,
  RedTeamConfig,
} from './types/conductor';

type TerminalTab =
  | 'CONTROL_TOWER'
  | 'COLLISION_ARBITRATION'
  | 'FUNDING'
  | 'BLACK_SWAN'
  | 'RED_TEAM'
  | 'AUDIT_LOG';

export default function App() {
  const { snapshot, wsState, error, setError, applySnapshot } = useConductorSocket();
  const [activeTab, setActiveTab] = useState<TerminalTab>('CONTROL_TOWER');
  const [busyAction, setBusyAction] = useState<string | null>(null);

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
        className="terminal-shell"
        style={{ justifyContent: 'center', alignItems: 'center', padding: '40px' }}
      >
        <div className="panel" style={{ maxWidth: '420px', width: '100%' }}>
          <div className="panel-header">
            <span className="panel-title">CONDUCTOR TERMINAL</span>
            <span className="pill pill-warn">{wsState}</span>
          </div>
          <div className="panel-body">
            <div className="mono">
              {error
                ? `Connection Error: ${error}`
                : 'Connecting to CONDUCTOR central simulation engine...'}
            </div>
          </div>
        </div>
      </div>
    );
  }

  const pendingGuardrails = snapshot.guardrails.filter(
    (g) => g.status === 'PENDING_APPROVAL'
  ).length;
  const warningCount = snapshot.collision.warnings.length;

  return (
    <div className="terminal-shell">
      <HeaderBar
        snapshot={snapshot}
        wsState={wsState}
        busyAction={busyAction}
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
      />

      <TelemetryStrip snapshot={snapshot} />

      <nav className="nav-tabs" aria-label="CONDUCTOR Modules">
        <button
          type="button"
          className={`nav-tab ${activeTab === 'CONTROL_TOWER' ? 'active' : ''}`}
          onClick={() => setActiveTab('CONTROL_TOWER')}
        >
          <Activity size={13} />
          CONTROL TOWER
        </button>

        <button
          type="button"
          className={`nav-tab ${activeTab === 'COLLISION_ARBITRATION' ? 'active' : ''}`}
          onClick={() => setActiveTab('COLLISION_ARBITRATION')}
        >
          <Layers size={13} />
          COLLISION &amp; ARBITRATION
          {warningCount > 0 && (
            <span className={`tab-count ${warningCount > 1 ? 'risk' : 'warn'}`}>
              {warningCount}
            </span>
          )}
        </button>

        <button
          type="button"
          className={`nav-tab ${activeTab === 'FUNDING' ? 'active' : ''}`}
          onClick={() => setActiveTab('FUNDING')}
        >
          <Clock size={13} />
          FUNDING CLOCK
        </button>

        <button
          type="button"
          className={`nav-tab ${activeTab === 'BLACK_SWAN' ? 'active' : ''}`}
          onClick={() => setActiveTab('BLACK_SWAN')}
        >
          <Flame size={13} />
          BLACK SWAN SIM
          {snapshot.black_swan.status === 'RUNNING' && (
            <span className="tab-count risk">LIVE</span>
          )}
        </button>

        <button
          type="button"
          className={`nav-tab ${activeTab === 'RED_TEAM' ? 'active' : ''}`}
          onClick={() => setActiveTab('RED_TEAM')}
        >
          <Cpu size={13} />
          RED TEAM &amp; GUARDRAILS
          {pendingGuardrails > 0 && (
            <span className="tab-count warn">{pendingGuardrails} PENDING</span>
          )}
        </button>

        <button
          type="button"
          className={`nav-tab ${activeTab === 'AUDIT_LOG' ? 'active' : ''}`}
          onClick={() => setActiveTab('AUDIT_LOG')}
        >
          <ScrollText size={13} />
          AUDIT LOG
          <span className="tab-count">{snapshot.audit_logs.length}</span>
        </button>
      </nav>

      {error && (
        <div className="error-toast">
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

      {snapshot.policy.crash_brake_active && activeTab !== 'CONTROL_TOWER' && (
        <div
          style={{
            margin: '10px 16px 0',
            padding: '7px 12px',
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
        {activeTab === 'CONTROL_TOWER' && (
          <>
            <FleetMonitor
              bots={snapshot.bots}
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

            <div className="grid-2">
              <CollisionEngine
                collision={snapshot.collision}
                manualPositions={snapshot.manual_positions}
                policy={snapshot.policy}
                compact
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

              <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                <SignalArbitration
                  bots={snapshot.bots}
                  decisions={snapshot.recent_decisions}
                  delayedQueue={snapshot.delayed_queue}
                  compact
                  onSubmitProbe={async (probe) => {
                    const res = await apiRequest<{
                      decision: ArbitrationDecision;
                      snapshot: ConductorSnapshot;
                    }>('/api/signals/probe', {
                      method: 'POST',
                      body: JSON.stringify(probe),
                    });
                    applySnapshot(res.snapshot);
                    return res.decision;
                  }}
                />

                <FundingClock
                  funding={snapshot.funding}
                  assets={snapshot.assets}
                  compact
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
              </div>
            </div>
          </>
        )}

        {activeTab === 'COLLISION_ARBITRATION' && (
          <>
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

            <SignalArbitration
              bots={snapshot.bots}
              decisions={snapshot.recent_decisions}
              delayedQueue={snapshot.delayed_queue}
              onSubmitProbe={async (probe) => {
                const res = await apiRequest<{
                  decision: ArbitrationDecision;
                  snapshot: ConductorSnapshot;
                }>('/api/signals/probe', {
                  method: 'POST',
                  body: JSON.stringify(probe),
                });
                applySnapshot(res.snapshot);
                return res.decision;
              }}
            />
          </>
        )}

        {activeTab === 'FUNDING' && (
          <FundingClock
            funding={snapshot.funding}
            assets={snapshot.assets}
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
        )}

        {activeTab === 'BLACK_SWAN' && (
          <BlackSwanSimulator
            blackSwan={snapshot.black_swan}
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

        {activeTab === 'AUDIT_LOG' && <AuditLog liveLogs={snapshot.audit_logs} />}
      </main>
    </div>
  );
}
