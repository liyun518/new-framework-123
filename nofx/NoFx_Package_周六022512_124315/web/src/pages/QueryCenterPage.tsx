import { useEffect, useMemo, useState } from 'react'
import { api } from '../lib/api'
import type { AccountInfo, DecisionAction, DecisionRecord, Position, Statistics, TraderInfo } from '../types'

export function QueryCenterPage() {
  const [traders, setTraders] = useState<TraderInfo[]>([])
  const [selectedTraderId, setSelectedTraderId] = useState<string>('')

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [account, setAccount] = useState<AccountInfo | null>(null)
  const [positions, setPositions] = useState<Position[]>([])
  const [statistics, setStatistics] = useState<Statistics | null>(null)
  const [decisionRecords, setDecisionRecords] = useState<DecisionRecord[]>([])

  const [activeTab, setActiveTab] = useState<'account' | 'positions' | 'decisions' | 'stats'>('decisions')

  const [symbolFilter, setSymbolFilter] = useState('')
  const [actionFilter, setActionFilter] = useState('')

  const decisionActions = useMemo(() => {
    const rows: Array<DecisionAction & { record_timestamp: string; cycle_number: number } > = []
    for (const r of decisionRecords || []) {
      const ts = r.timestamp
      const cycle = r.cycle_number
      for (const a of r.decisions || []) {
        rows.push({ ...a, record_timestamp: ts, cycle_number: cycle })
      }
    }
    return rows
  }, [decisionRecords])

  const filteredDecisionActions = useMemo(() => {
    const sym = symbolFilter.trim().toLowerCase()
    const act = actionFilter.trim().toLowerCase()
    return (decisionActions || []).filter((d) => {
      const okSym = !sym || String(d.symbol || '').toLowerCase().includes(sym)
      const okAct = !act || String(d.action || '').toLowerCase() === act
      return okSym && okAct
    })
  }, [decisionActions, symbolFilter, actionFilter])

  const refreshAll = async (traderId: string) => {
    if (!traderId) return
    setLoading(true)
    setError(null)
    try {
      const [acc, pos, dec, stats] = await Promise.all([
        api.getAccount(traderId),
        api.getPositions(traderId),
        api.getDecisions(traderId),
        api.getStatistics(traderId),
      ])
      setAccount(acc)
      setPositions(Array.isArray(pos) ? pos : [])
      setDecisionRecords(Array.isArray(dec) ? dec : [])
      setStatistics(stats)
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    ;(async () => {
      try {
        const list = await api.getTraders()
        setTraders(Array.isArray(list) ? list : [])
        if (Array.isArray(list) && list.length > 0) {
          setSelectedTraderId(list[0].trader_id)
        }
      } catch (e) {
        setError(e instanceof Error ? e.message : '获取交易员列表失败')
      }
    })()
  }, [])

  useEffect(() => {
    if (selectedTraderId) {
      refreshAll(selectedTraderId)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedTraderId])

  return (
    <main className="max-w-[1920px] mx-auto px-6 py-6 pt-24">
      <div className="flex items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-3">
          <h1 className="text-lg font-bold" style={{ color: '#EAECEF' }}>
            查询中心
          </h1>
          <span className="text-xs" style={{ color: '#848E9C' }}>
            账户 / 持仓 / 决策 / 统计
          </span>
        </div>

        <div className="flex items-center gap-2">
          <select
            value={selectedTraderId}
            onChange={(e) => setSelectedTraderId(e.target.value)}
            className="px-2 py-1 rounded text-xs"
            style={{ background: '#1E2329', border: '1px solid #2B3139', color: '#EAECEF' }}
          >
            {traders.length === 0 ? (
              <option value="">暂无交易员</option>
            ) : (
              traders.map((t) => (
                <option key={t.trader_id} value={t.trader_id}>
                  {t.trader_name} ({t.trader_id.slice(0, 4)})
                </option>
              ))
            )}
          </select>

          <button
            type="button"
            onClick={() => selectedTraderId && refreshAll(selectedTraderId)}
            disabled={!selectedTraderId || loading}
            className="px-3 py-1 rounded text-xs font-medium"
            style={{ background: '#F0B90B', color: '#0B0E11', opacity: !selectedTraderId || loading ? 0.5 : 1 }}
          >
            {loading ? '加载中...' : '刷新'}
          </button>
        </div>
      </div>

      {error && (
        <div className="mb-4 p-3 rounded" style={{ background: 'rgba(246,70,93,0.12)', border: '1px solid rgba(246,70,93,0.35)' }}>
          <div className="text-sm" style={{ color: '#F6465D' }}>{error}</div>
        </div>
      )}

      <div className="flex items-center gap-2 mb-4">
        {([
          { key: 'decisions', label: '决策记录' },
          { key: 'positions', label: '持仓' },
          { key: 'account', label: '账户' },
          { key: 'stats', label: '统计' },
        ] as const).map((item) => (
          <button
            key={item.key}
            type="button"
            onClick={() => setActiveTab(item.key)}
            className="px-3 py-1 rounded text-xs font-bold"
            style={{
              background: activeTab === item.key ? 'rgba(240,185,11,0.15)' : 'transparent',
              border: `1px solid ${activeTab === item.key ? '#F0B90B' : '#2B3139'}`,
              color: activeTab === item.key ? '#F0B90B' : '#848E9C',
            }}
          >
            {item.label}
          </button>
        ))}
      </div>

      {activeTab === 'account' && (
        <div className="p-4 rounded" style={{ background: '#0B0E11', border: '1px solid #2B3139' }}>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <StatBox label="总权益" value={account?.total_equity ?? '--'} />
            <StatBox label="可用余额" value={account?.available_balance ?? '--'} />
            <StatBox label="未实现盈亏" value={account?.unrealized_profit ?? '--'} />
            <StatBox label="保证金占用" value={account?.margin_used ?? '--'} />
          </div>
        </div>
      )}

      {activeTab === 'positions' && (
        <div className="p-4 rounded" style={{ background: '#0B0E11', border: '1px solid #2B3139' }}>
          {positions.length === 0 ? (
            <div className="text-sm" style={{ color: '#848E9C' }}>暂无持仓</div>
          ) : (
            <div className="overflow-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr style={{ color: '#848E9C' }}>
                    <th className="text-left py-2">交易对</th>
                    <th className="text-left py-2">方向</th>
                    <th className="text-right py-2">杠杆</th>
                    <th className="text-right py-2">开仓价</th>
                    <th className="text-right py-2">标记价</th>
                    <th className="text-right py-2">数量</th>
                    <th className="text-right py-2">未实现盈亏</th>
                  </tr>
                </thead>
                <tbody>
                  {positions.map((p, idx) => (
                    <tr key={`${p.symbol}-${idx}`} style={{ borderTop: '1px solid #1E2329', color: '#EAECEF' }}>
                      <td className="py-2">{p.symbol}</td>
                      <td className="py-2">{p.side}</td>
                      <td className="py-2 text-right">{p.leverage ?? '--'}</td>
                      <td className="py-2 text-right">{p.entry_price ?? '--'}</td>
                      <td className="py-2 text-right">{p.mark_price ?? '--'}</td>
                      <td className="py-2 text-right">{p.quantity ?? '--'}</td>
                      <td className="py-2 text-right">{p.unrealized_pnl ?? '--'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {activeTab === 'stats' && (
        <div className="p-4 rounded" style={{ background: '#0B0E11', border: '1px solid #2B3139' }}>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <StatBox label="总周期" value={statistics?.total_cycles ?? '--'} />
            <StatBox label="成功周期" value={statistics?.successful_cycles ?? '--'} />
            <StatBox label="失败周期" value={statistics?.failed_cycles ?? '--'} />
            <StatBox label="开仓次数" value={statistics?.total_open_positions ?? '--'} />
          </div>
        </div>
      )}

      {activeTab === 'decisions' && (
        <div className="p-4 rounded" style={{ background: '#0B0E11', border: '1px solid #2B3139' }}>
          <div className="flex flex-wrap items-center gap-2 mb-3">
            <input
              value={symbolFilter}
              onChange={(e) => setSymbolFilter(e.target.value)}
              placeholder="按交易对筛选（例如 BTC）"
              className="px-2 py-1 rounded text-xs"
              style={{ background: '#1E2329', border: '1px solid #2B3139', color: '#EAECEF' }}
            />
            <select
              value={actionFilter}
              onChange={(e) => setActionFilter(e.target.value)}
              className="px-2 py-1 rounded text-xs"
              style={{ background: '#1E2329', border: '1px solid #2B3139', color: '#EAECEF' }}
            >
              <option value="">全部动作</option>
              <option value="open_long">open_long</option>
              <option value="open_short">open_short</option>
              <option value="close_long">close_long</option>
              <option value="close_short">close_short</option>
              <option value="hold">hold</option>
              <option value="wait">wait</option>
            </select>
            <span className="text-xs" style={{ color: '#848E9C' }}>
              共 {filteredDecisionActions.length} 条
            </span>
          </div>

          {filteredDecisionActions.length === 0 ? (
            <div className="text-sm" style={{ color: '#848E9C' }}>暂无决策记录</div>
          ) : (
            <div className="overflow-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr style={{ color: '#848E9C' }}>
                    <th className="text-left py-2">时间</th>
                    <th className="text-right py-2">周期</th>
                    <th className="text-left py-2">交易对</th>
                    <th className="text-left py-2">动作</th>
                    <th className="text-right py-2">置信度</th>
                    <th className="text-right py-2">杠杆</th>
                    <th className="text-left py-2">原因</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredDecisionActions.slice(0, 300).map((d, idx) => (
                    <tr key={`${d.record_timestamp}-${d.symbol}-${idx}`} style={{ borderTop: '1px solid #1E2329', color: '#EAECEF' }}>
                      <td className="py-2">{String(d.record_timestamp || '').replace('T', ' ').replace('Z', '')}</td>
                      <td className="py-2 text-right">{d.cycle_number}</td>
                      <td className="py-2">{d.symbol}</td>
                      <td className="py-2">{d.action}</td>
                      <td className="py-2 text-right">{d.confidence ?? '--'}</td>
                      <td className="py-2 text-right">{d.leverage ?? '--'}</td>
                      <td className="py-2">{d.reasoning || ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </main>
  )
}

function StatBox({ label, value }: { label: string; value: any }) {
  return (
    <div className="p-3 rounded" style={{ background: '#1E2329', border: '1px solid #2B3139' }}>
      <div className="text-[10px]" style={{ color: '#848E9C' }}>{label}</div>
      <div className="text-sm font-bold" style={{ color: '#EAECEF' }}>{String(value)}</div>
    </div>
  )
}
