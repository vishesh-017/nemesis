import { Activity, Flame, Loader2, RefreshCw, RotateCcw, ShieldCheck, Webhook } from 'lucide-react';
import type { WsConnectionState } from '../hooks/useNemesisSocket';
import type { MainTab, TerminalStateSnapshot } from '../types/nemesis';
import { fmtBps, fmtPct, fmtPrice, fmtUsd } from '../utils/format';

interface LiveTopBarProps {
  snapshot: TerminalStateSnapshot;
  wsState: WsConnectionState;
  activeTab: MainTab;
  busy: string | null;
  onSelectTab: (tab: MainTab) => void;
  onSyncNow: () => void;
  onReset: () => void;
}

export function LiveTopBar({
  snapshot,
  wsState,
  activeTab,
  busy,
  onSelectTab,
  onSyncNow,
  onReset,
}: LiveTopBarProps) {
  const corrEth = snapshot.empirical_correlations['BTCUSD_ETHUSD'] ?? 0.85;
  const corrSol = snapshot.empirical_correlations['BTCUSD_SOLUSD'] ?? 0.82;
  const topTickers = snapshot.tickers.slice(0, 4);

  return (
    <header style={{ background: '#090c12', borderBottom: '1px solid var(--border-subtle)', padding: '12px 20px' }}>
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: '12px',
          marginBottom: '10px',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <div
              style={{
                width: '30px',
                height: '30px',
                borderRadius: '6px',
                background: 'linear-gradient(135deg, #10b981, #059669)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                fontWeight: 800,
                color: '#04120c',
                fontSize: '14px',
              }}
            >
              N
            </div>
            <div>
              <div style={{ fontWeight: 800, fontSize: '15px', letterSpacing: '0.06em' }}>
                NEMESIS <span className="text-muted" style={{ fontWeight: 500, fontSize: '12px' }}>// Live Delta Risk Governor</span>
              </div>
              <div className="text-muted" style={{ fontSize: '11.5px' }}>
                Pre-Trade Portfolio Collision, L2 Book Slippage &amp; Auto-Hedge Gateway for Delta Exchange
              </div>
            </div>
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
          <span
            className={`pill ${snapshot.delta_auth_connected ? 'pill-allow' : 'pill-warn'}`}
            title={
              snapshot.delta_auth_connected
                ? `Authenticated to ${snapshot.delta_base_url} (UID ${snapshot.delta_user_id})`
                : snapshot.delta_auth_error || 'Check API key IP whitelist'
            }
          >
            <span
              className="ws-dot"
              style={{
                background: snapshot.delta_auth_connected ? '#10b981' : '#f59e0b',
                marginRight: '6px',
              }}
            />
            {snapshot.delta_auth_connected
              ? `DELTA AUTH UID ${snapshot.delta_user_id} · BAL ${fmtUsd(snapshot.real_wallet_equity_usd, false, 2)}`
              : `DELTA MARKET LIVE · AUTH: ${snapshot.delta_auth_error ?? 'UNCONNECTED'}`}
          </span>

          <span className={`ws-badge ${wsState === 'CONNECTED' ? 'connected' : ''}`}>
            <span className="ws-dot" />
            {wsState === 'CONNECTED' ? 'WS LIVE' : wsState}
          </span>

          <button
            type="button"
            className="btn btn-xs"
            disabled={busy !== null}
            onClick={onSyncNow}
            title="Sync Delta Exchange wallet balances, L2 tickers, and 15m candles now"
          >
            {busy === 'sync' ? <Loader2 size={12} className="spin" /> : <RefreshCw size={12} />}
            SYNC DELTA
          </button>

          <button
            type="button"
            className="btn btn-xs"
            disabled={busy !== null}
            onClick={onReset}
            title="Reset workspace slots and counters"
          >
            <RotateCcw size={12} />
            RESET
          </button>
        </div>
      </div>

      {/* Live Delta Ticker & Navigation Strip */}
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: '10px',
          paddingTop: '8px',
          borderTop: '1px solid var(--border-subtle)',
        }}
      >
        <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
          <button
            type="button"
            className={`btn btn-xs ${activeTab === 'GATEWAY' ? 'btn-primary' : ''}`}
            onClick={() => onSelectTab('GATEWAY')}
          >
            <ShieldCheck size={13} />
            1. PRE-TRADE GATEWAY (LIVE)
          </button>
          <button
            type="button"
            className={`btn btn-xs ${activeTab === 'STRESS' ? 'btn-primary' : ''}`}
            onClick={() => onSelectTab('STRESS')}
          >
            <Flame size={13} />
            2. CRASH &amp; CORR STRESS LAB
          </button>
          <button
            type="button"
            className={`btn btn-xs ${activeTab === 'WEBHOOK_VALUE' ? 'btn-primary' : ''}`}
            onClick={() => onSelectTab('WEBHOOK_VALUE')}
          >
            <Webhook size={13} />
            3. WEBHOOKS, LEDGER &amp; DELTA VALUE
          </button>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '14px', flexWrap: 'wrap', fontSize: '11.5px' }}>
          {topTickers.map((t) => (
            <div key={t.symbol} className="mono" style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              <span className="text-muted" style={{ fontWeight: 600 }}>{t.symbol}</span>
              <span style={{ fontWeight: 700 }}>{fmtPrice(t.mark_price)}</span>
              <span className={t.change_24h_pct >= 0 ? 'text-pos' : 'text-neg'} style={{ fontSize: '10.5px' }}>
                {fmtPct(t.change_24h_pct, true, 1)}
              </span>
              <span className="text-muted" style={{ fontSize: '10.5px' }}>
                F:{fmtBps(t.funding_rate_8h_bps, true)}
              </span>
            </div>
          ))}
          <span className="pill pill-info mono" title="Live Pearson correlation computed directly from Delta Exchange 15m OHLC candles">
            <Activity size={11} style={{ marginRight: '4px' }} />
            LIVE 15M ρ(BTC,ETH)={corrEth.toFixed(2)} · ρ(BTC,SOL)={corrSol.toFixed(2)}
          </span>
        </div>
      </div>
    </header>
  );
}
