import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { MarketTickPoint } from '../types/conductor';
import { fmtPrice, fmtUsd } from '../utils/format';

interface LiveTelemetryChartProps {
  history: MarketTickPoint[];
  correlatedCapUsd: number;
}

export function LiveTelemetryChart({
  history,
  correlatedCapUsd,
}: LiveTelemetryChartProps) {
  const btcVals = history.map((h) => h.btc_price);
  const btcSpan =
    btcVals.length > 1 ? Math.max(...btcVals) - Math.min(...btcVals) : 0;
  const formatBtcAxis = (v: number) =>
    btcSpan < 1500
      ? `$${Math.round(v).toLocaleString('en-US')}`
      : `$${(v / 1000).toFixed(1)}k`;

  const ethVals = history.map((h) => h.eth_price);
  const ethSpan =
    ethVals.length > 1 ? Math.max(...ethVals) - Math.min(...ethVals) : 0;
  const formatEthAxis = (v: number) =>
    ethSpan < 50 ? `$${v.toFixed(1)}` : `$${Math.round(v).toLocaleString('en-US')}`;

  return (
    <section className="panel" aria-label="Real-Time Portfolio & Market Telemetry">
      <div className="panel-header">
        <div className="panel-title-wrap">
          <span className="panel-title">Live Portfolio &amp; Exposure Telemetry</span>
          <span className="panel-subtitle">
            Real-time portfolio equity, correlated exposure (cap {fmtUsd(correlatedCapUsd)}), and mark path
          </span>
        </div>
        <span className="pill">{history.length} TICKS</span>
      </div>
      <div className="panel-body">
        <div className="grid-2">
          <div style={{ height: '205px', minWidth: 0 }}>
            <div className="field-label">
              Portfolio Equity &amp; Correlated Exposure vs Cap (Red Dashed = {fmtUsd(correlatedCapUsd)} Cap)
            </div>
            <ResponsiveContainer width="100%" height="90%">
              <LineChart data={history} margin={{ top: 6, right: 12, left: 6, bottom: 0 }}>
                <CartesianGrid stroke="#1c212c" strokeDasharray="3 3" />
                <XAxis
                  dataKey="tick"
                  stroke="#64748b"
                  fontSize={10.5}
                  tickFormatter={(v: number) => `T${v}`}
                />
                <YAxis
                  stroke="#7e8fa8"
                  fontSize={10.5}
                  width={56}
                  domain={['auto', 'auto']}
                  tickFormatter={(v: number) => `$${(v / 1000).toFixed(0)}k`}
                  label={{
                    value: 'USD',
                    angle: -90,
                    position: 'insideLeft',
                    offset: 4,
                    fill: '#7e8fa8',
                    fontSize: 10,
                  }}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#0c0e13',
                    borderColor: '#2c3445',
                    fontSize: '11px',
                    fontFamily: 'JetBrains Mono, monospace',
                  }}
                  formatter={(v: number) => fmtUsd(v, false, 2)}
                />
                <Legend verticalAlign="top" height={24} wrapperStyle={{ fontSize: '10.5px' }} />
                <ReferenceLine
                  y={correlatedCapUsd}
                  stroke="#ef4444"
                  strokeDasharray="4 3"
                />
                <Line
                  type="monotone"
                  dataKey="equity"
                  name="Portfolio Equity"
                  stroke="#10b981"
                  strokeWidth={2}
                  dot={false}
                  isAnimationActive={false}
                />
                <Line
                  type="monotone"
                  dataKey="correlated_exposure_usd"
                  name="Correlated Exposure"
                  stroke="#f59e0b"
                  strokeWidth={2}
                  dot={false}
                  isAnimationActive={false}
                />
                <Line
                  type="monotone"
                  dataKey="gross_exposure_usd"
                  name="Gross Exposure"
                  stroke="#60a5fa"
                  strokeWidth={1.5}
                  dot={false}
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>

          <div style={{ height: '205px', minWidth: 0 }}>
            <div className="field-label">
              BTC-PERP &amp; ETH-PERP Mark Prices
            </div>
            <ResponsiveContainer width="100%" height="90%">
              <LineChart data={history} margin={{ top: 6, right: 12, left: 8, bottom: 0 }}>
                <CartesianGrid stroke="#1c212c" strokeDasharray="3 3" />
                <XAxis
                  dataKey="tick"
                  stroke="#64748b"
                  fontSize={10.5}
                  tickFormatter={(v: number) => `T${v}`}
                />
                <YAxis
                  yAxisId="btc"
                  stroke="#f59e0b"
                  fontSize={10.5}
                  width={62}
                  domain={['auto', 'auto']}
                  tickFormatter={formatBtcAxis}
                  label={{
                    value: 'BTC $',
                    angle: -90,
                    position: 'insideLeft',
                    fill: '#f59e0b',
                    fontSize: 9.5,
                  }}
                />
                <YAxis
                  yAxisId="eth"
                  orientation="right"
                  stroke="#60a5fa"
                  fontSize={10.5}
                  width={56}
                  domain={['auto', 'auto']}
                  tickFormatter={formatEthAxis}
                  label={{
                    value: 'ETH $',
                    angle: 90,
                    position: 'insideRight',
                    fill: '#60a5fa',
                    fontSize: 9.5,
                  }}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#0c0e13',
                    borderColor: '#2c3445',
                    fontSize: '11px',
                    fontFamily: 'JetBrains Mono, monospace',
                  }}
                  formatter={(v: number) => fmtPrice(v)}
                />
                <Legend verticalAlign="top" height={24} wrapperStyle={{ fontSize: '10.5px' }} />
                <Line
                  yAxisId="btc"
                  type="monotone"
                  dataKey="btc_price"
                  name="BTC-PERP [SIM]"
                  stroke="#f59e0b"
                  strokeWidth={2}
                  dot={false}
                  isAnimationActive={false}
                />
                <Line
                  yAxisId="eth"
                  type="monotone"
                  dataKey="eth_price"
                  name="ETH-PERP [SIM]"
                  stroke="#60a5fa"
                  strokeWidth={1.8}
                  dot={false}
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
    </section>
  );
}
