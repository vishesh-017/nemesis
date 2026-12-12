import {
  ChevronLeft,
  ChevronRight,
  Loader2,
  Play,
  RotateCcw,
  ShieldCheck,
  X,
} from 'lucide-react';
import type { ConductorSnapshot } from '../types/conductor';
import { fmtBps, fmtCountdown, fmtUsd } from '../utils/format';

export interface DemoStepSpec {
  step: number;
  shortTitle: string;
  title: string;
  description: string;
  ctaLabel: string;
}

export const DEMO_STEPS: DemoStepSpec[] = [
  {
    step: 1,
    shortTitle: 'Safe Bots',
    title: 'Step 1 · Four Individually Safe Bots',
    description:
      'All four algorithmic bots operate inside conservative individual limits (<35% each) with comfortable combined portfolio headroom.',
    ctaLabel: 'NEXT: INJECT SIGNALS',
  },
  {
    step: 2,
    shortTitle: 'Accumulate',
    title: 'Step 2 · Inject Signals & Accumulate Positions',
    description:
      'BUY signals pass arbitration individually and build long exposure across BTC Trend, BTC Dip, and ETH Vol strategies.',
    ctaLabel: 'NEXT: REVEAL COLLISION',
  },
  {
    step: 3,
    shortTitle: 'BTC Collision',
    title: 'Step 3 · Reveal Combined BTC Exposure Collision',
    description:
      'Each bot still passes its own limit (<77%), but together with an unattributed manual desk trade they breach the shared portfolio cap.',
    ctaLabel: 'NEXT: FUNDING & SNAPSHOT',
  },
  {
    step: 4,
    shortTitle: 'Funding Gate',
    title: 'Step 4 · Funding Countdown & Signal Approaching Snapshot',
    description:
      'Inside the 30s settlement window, Rule 8 prices 100% of BTC funding into execution cost alongside fees and slippage.',
    ctaLabel: 'NEXT: CONFIGURE BLACK SWAN',
  },
  {
    step: 5,
    shortTitle: 'Black Swan',
    title: 'Step 5 · Configure & Trigger Black Swan',
    description:
      'Customize BTC/ETH crash depth, crash speed, volatility, funding shock, and slippage, then launch the twin-portfolio stress test.',
    ctaLabel: 'NEXT: RUN & COMPARE FLEETS',
  },
  {
    step: 6,
    shortTitle: 'Twin Fleet',
    title: 'Step 6 · Unprotected vs Protected Fleet Side by Side',
    description:
      'Compare identical starting portfolios under the exact same market path: Uncoordinated Fleet A vs NEMESIS-Arbitrated Fleet B.',
    ctaLabel: 'NEXT: EVOLVE RED TEAM',
  },
  {
    step: 7,
    shortTitle: 'Red Team GA',
    title: 'Step 7 · Run Red Team to Discover Worse Scenario',
    description:
      'Evolutionary genetic search evolves bounded crash, speed, volatility, funding, and slippage genomes to maximize portfolio stress.',
    ctaLabel: 'NEXT: PROPOSE GUARDRAIL',
  },
  {
    step: 8,
    shortTitle: 'Human Approval',
    title: 'Step 8 · Propose Guardrail & Request Human Approval',
    description:
      'Review Red Team’s counterfactual crash drawdown savings vs calm-market opportunity cost and explicitly approve or reject activation.',
    ctaLabel: 'NEXT: REPLAY WITH GUARDRAIL',
  },
  {
    step: 9,
    shortTitle: 'Guarded Replay',
    title: 'Step 9 · Replay Scenario with Approved Guardrail',
    description:
      'Re-run the discovered worst-case stress scenario with the human-approved guardrail active against Uncoordinated and Base NEMESIS.',
    ctaLabel: 'NEXT: FINAL REPORT & AUDIT',
  },
  {
    step: 10,
    shortTitle: 'Final Audit',
    title: 'Step 10 · Final Performance Comparison & Audit Trail',
    description:
      'Inspect the complete 3-way performance delta alongside every timestamped signal, fill, warning, GA search, and human approval.',
    ctaLabel: 'RESTART TOUR AT STEP 1',
  },
];

interface GuidedDemoBarProps {
  snapshot: ConductorSnapshot;
  currentStep: number;
  busyAction: string | null;
  onSelectStep: (step: number, execute: boolean) => void;
  onResetDemo: () => void;
  onExitDemo: () => void;
}

export function GuidedDemoBar({
  snapshot,
  currentStep,
  busyAction,
  onSelectStep,
  onResetDemo,
  onExitDemo,
}: GuidedDemoBarProps) {
  const stepSpec = DEMO_STEPS.find((s) => s.step === currentStep) ?? DEMO_STEPS[0];
  const coll = snapshot.collision;
  const btcAsset = snapshot.assets.find((a) => a.symbol === 'BTC-PERP')!;
  const btcSummary = coll.assets.find((a) => a.asset === 'BTC-PERP')!;
  const bs = snapshot.black_swan;
  const rt = snapshot.red_team;
  const pendingGuardrails = snapshot.guardrails.filter((g) => g.status === 'PENDING_APPROVAL');
  const activeGuardrails = snapshot.guardrails.filter((g) => g.status === 'ACTIVE');

  const isStreamingOrBusy =
    busyAction !== null || bs.status === 'RUNNING' || rt.status === 'RUNNING';

  const liveReadout = (() => {
    switch (currentStep) {
      case 1:
        return `Max Bot ${coll.max_individual_bot_utilization_pct.toFixed(1)}% · Shared Cap ${coll.correlated_cap_utilization_pct.toFixed(1)}% · ${coll.warnings.length} warns`;
      case 2: {
        const allowCount = snapshot.bots.reduce((acc, b) => acc + b.signals_allowed, 0);
        return `Gross ${fmtUsd(coll.total_gross_exposure_usd)} · Max Bot ${coll.max_individual_bot_utilization_pct.toFixed(1)}% · ${allowCount} fills`;
      }
      case 3:
        return `BTC Net ${fmtUsd(btcSummary.net_exposure_usd, true)} · Corr ${fmtUsd(coll.correlated_directional_exposure_usd)} (${coll.correlated_cap_utilization_pct.toFixed(1)}%)`;
      case 4:
        return `Countdown ${fmtCountdown(snapshot.funding.countdown_seconds)} · BTC ${fmtBps(btcAsset.funding_rate_8h_bps, true)} · Est ${fmtUsd(snapshot.funding.net_projected_funding_usd, true, 2)}`;
      case 5:
        return `BTC -${bs.config.btc_crash_pct}% / ETH -${bs.config.eth_crash_pct}% · Vol ${bs.config.volatility_pct}% · ${bs.status}`;
      case 6:
        if (bs.unprotected_summary && bs.protected_summary) {
          return `Port A ${fmtUsd(bs.unprotected_summary.net_pnl_usd, true)} vs Port B ${fmtUsd(bs.protected_summary.net_pnl_usd, true)} · Delta ${fmtUsd(bs.capital_saved_usd, true)}`;
        }
        return `Black Swan ${bs.status} (${bs.current_step}/${bs.total_steps})`;
      case 7:
        return `GA ${rt.status} · Gen ${rt.current_generation}/${rt.total_generations}${rt.worst_case_scenario ? ` · Worst ${rt.worst_case_scenario.worst_case_score.toFixed(2)}` : ''}`;
      case 8:
        if (pendingGuardrails.length > 0) return `Pending Human Approval: ${pendingGuardrails[0].title}`;
        if (activeGuardrails.length > 0) return `ACTIVE: ${activeGuardrails[0].title}`;
        return 'Run Red Team GA to generate a guardrail proposal';
      case 9:
        if (bs.baseline_protected_summary && bs.protected_summary) {
          return `Base ${fmtUsd(bs.baseline_protected_summary.ending_equity_usd)} → Guarded ${fmtUsd(bs.protected_summary.ending_equity_usd)} (${fmtUsd(bs.guardrail_delta_usd ?? 0, true)})`;
        }
        return `${activeGuardrails.length} active guardrail(s) ready`;
      case 10:
      default:
        return `${snapshot.audit_logs.length} SQLite logs · ${activeGuardrails.length} active guardrail(s)`;
    }
  })();

  const blockedStep9 = currentStep === 8 && activeGuardrails.length === 0;

  const handlePrimaryCta = () => {
    if (currentStep >= 10) {
      onResetDemo();
    } else {
      onSelectStep(currentStep + 1, true);
    }
  };

  return (
    <section className="demo-dock" aria-label="Active Guided Walkthrough Step">
      <div className="demo-dock-top">
        <div className="demo-badge-group">
          <span className="pill pill-info">STEP {String(currentStep).padStart(2, '0')} / 10</span>
          <span className="demo-step-title">{stepSpec.title}</span>
          <span className="mono demo-readout">{liveReadout}</span>
        </div>

        <div className="demo-actions">
          <button
            type="button"
            className="btn btn-xs"
            disabled={isStreamingOrBusy || currentStep <= 1}
            onClick={() => onSelectStep(currentStep - 1, false)}
            title="Go to previous step"
          >
            <ChevronLeft size={12} />
            PREV
          </button>

          <button
            type="button"
            className={`btn btn-xs ${currentStep === 10 ? 'btn-allow' : 'btn-primary'}`}
            disabled={isStreamingOrBusy || blockedStep9}
            onClick={handlePrimaryCta}
          >
            {isStreamingOrBusy ? (
              <Loader2 size={12} className="spin" />
            ) : currentStep === 8 && blockedStep9 ? (
              <ShieldCheck size={12} />
            ) : currentStep === 10 ? (
              <RotateCcw size={12} />
            ) : (
              <Play size={12} />
            )}
            {isStreamingOrBusy
              ? 'EXECUTING...'
              : blockedStep9
                ? 'APPROVE GUARDRAIL BELOW TO UNLOCK'
                : stepSpec.ctaLabel}
            {!isStreamingOrBusy && !blockedStep9 && currentStep < 10 && <ChevronRight size={12} />}
          </button>

          <button
            type="button"
            className="btn btn-xs"
            disabled={busyAction !== null}
            onClick={onExitDemo}
            title="Exit guided walkthrough banner (state remains active)"
            aria-label="Exit guided walkthrough"
          >
            <X size={12} />
          </button>
        </div>
      </div>

      <div className="text-sec" style={{ fontSize: '12px' }}>
        {stepSpec.description}
      </div>
    </section>
  );
}
