'use client'
import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  CartesianGrid,
} from 'recharts'
import { PortfolioSnapshot } from '@/types'
import { usePrivateMode } from '@/context/PrivateModeContext'
import { useDarkMode } from '@/context/DarkModeContext'
import { formatINRCompact } from '@/lib/formatters'

function formatDate(value: string | number) {
  const d = new Date(value)
  return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: '2-digit' })
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
function NetWorthTooltip({ active, payload, label }: any) {
  const { isPrivate } = usePrivateMode()
  if (!active || !payload?.length) return null
  const value = payload[0].value
  return (
    <div style={{
      background: '#1a1a18',
      border: '1px solid rgba(255,255,255,0.08)',
      borderRadius: 8,
      padding: '8px 12px',
      boxShadow: '0 4px 16px rgba(0,0,0,0.25)',
    }}>
      <p style={{ color: '#a0a09c', fontSize: 10, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.1em', marginBottom: 4 }}>
        {label ? formatDate(label) : ''}
      </p>
      <p style={{ color: '#fff', fontSize: 13, fontFamily: 'var(--font-dm-mono, monospace)', fontWeight: 500 }}>
        {isPrivate ? '*****' : formatINRCompact(value)}
      </p>
    </div>
  )
}

interface NetWorthChartProps {
  data: PortfolioSnapshot[]
  loading?: boolean
}

export function NetWorthChart({ data, loading }: NetWorthChartProps) {
  const { isPrivate } = usePrivateMode()
  const { isDark } = useDarkMode()
  const tickColor = isDark ? '#9a9a96' : '#6b6b67'
  if (loading) {
    return <div className="h-48 animate-pulse rounded bg-border" />
  }
  if (!data || data.length === 0) {
    return (
      <div className="flex h-48 items-center justify-center text-sm text-tertiary">
        No snapshot data yet — data appears after the first daily refresh.
      </div>
    )
  }

  const chartData = data.map((s) => ({
    // a time axis, so months without a snapshot take their real width
    date: new Date(s.date).getTime(),
    value: s.total_value_inr,
  }))

  const values = chartData.map((d) => d.value)
  const minVal = Math.min(...values)
  const maxVal = Math.max(...values)
  const padding = (maxVal - minVal) * 0.1 || maxVal * 0.05

  return (
    <ResponsiveContainer width="100%" height={200}>
      <AreaChart data={chartData} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id="netWorthGradient" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#c9a96e" stopOpacity={0.3} />
            <stop offset="95%" stopColor="#c9a96e" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke={isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)'} vertical={false} />
        <XAxis
          dataKey="date"
          type="number"
          scale="time"
          domain={['dataMin', 'dataMax']}
          tickFormatter={formatDate}
          tick={{ fill: tickColor, fontSize: 10 }}
          tickLine={false}
          axisLine={false}
        />
        <YAxis
          tickFormatter={(v) => isPrivate ? '*****' : formatINRCompact(v)}
          tick={{ fill: tickColor, fontSize: 10 }}
          tickLine={false}
          axisLine={false}
          domain={[Math.max(0, minVal - padding), maxVal + padding]}
          width={52}
        />
        <Tooltip content={<NetWorthTooltip />} />
        <Area
          type="monotone"
          dataKey="value"
          stroke="#c9a96e"
          strokeWidth={2}
          fill="url(#netWorthGradient)"
          dot={false}
          activeDot={{ r: 4, fill: '#c9a96e', strokeWidth: 0 }}
        />
      </AreaChart>
    </ResponsiveContainer>
  )
}
