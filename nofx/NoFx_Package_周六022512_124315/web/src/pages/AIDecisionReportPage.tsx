import { useMemo, useState } from 'react'
import useSWR from 'swr'
import HeaderBar from '../components/HeaderBar'
import { Container } from '../components/Container'
import { api } from '../lib/api'
import type { DecisionRecord, TraderInfo } from '../types'
import { useAuth } from '../contexts/AuthContext'
import { useLanguage } from '../contexts/LanguageContext'

function safeNumber(v: any): number | null {
  const n = typeof v === 'number' ? v : Number(v)
  return Number.isFinite(n) ? n : null
}

function formatNumber(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined) return '-'
  return v.toFixed(digits)
}

function extractEquity(d: DecisionRecord): number | null {
  const bal = safeNumber((d as any)?.account_state?.total_balance)
  const upnl = safeNumber((d as any)?.account_state?.total_unrealized_profit)
  if (bal === null && upnl === null) return null
  return (bal || 0) + (upnl || 0)
}

function parseDecisionJson(decisionJson: string): any {
  try {
    return JSON.parse(decisionJson)
  } catch {
    return null
  }
}

async function copyToClipboard(text: string) {
  await navigator.clipboard.writeText(text)
}

function downloadText(text: string, filename: string) {
  const blob = new Blob([text], { type: 'application/json;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

export function AIDecisionReportPage() {
  const { user, token, logout } = useAuth()
  const { language, setLanguage } = useLanguage()

  const { data: traders } = useSWR<TraderInfo[]>(
    user && token ? 'traders' : null,
    api.getTraders,
    { refreshInterval: 15000 }
  )

  const [selectedTraderId, setSelectedTraderId] = useState<string | undefined>(
    undefined
  )

  const effectiveTraderId = useMemo(() => {
    if (selectedTraderId) return selectedTraderId
    if (traders && traders.length > 0) return traders[0].trader_id
    return undefined
  }, [selectedTraderId, traders])

  const { data: decisions, isLoading, error } = useSWR<DecisionRecord[]>(
    user && token && effectiveTraderId
      ? `ai-decision-report-decisions-${effectiveTraderId}`
      : null,
    () => api.getDecisions(effectiveTraderId),
    { refreshInterval: 15000 }
  )

  const summary = useMemo(() => {
    const list = decisions || []

    let openCount = 0
    let closeCount = 0
    let buyCount = 0
    let sellCount = 0
    let successCycles = 0
    let failedCycles = 0

    const equities: number[] = []

    for (const d of list) {
      if (d.success) successCycles += 1
      else failedCycles += 1

      const eq = extractEquity(d)
      if (eq !== null) equities.push(eq)

      for (const a of d.decisions || []) {
        const act = (a.action || '').toLowerCase()
        if (act === 'open_long') {
          openCount += 1
          buyCount += 1
        } else if (act === 'open_short') {
          openCount += 1
          sellCount += 1
        } else if (act === 'close_long' || act === 'close_short') {
          closeCount += 1
        }
      }
    }

    const pnl =
      equities.length >= 2
        ? equities[equities.length - 1] - equities[0]
        : null

    return {
      totalCycles: list.length,
      successCycles,
      failedCycles,
      openCount,
      closeCount,
      buyCount,
      sellCount,
      equityStart: equities.length ? equities[0] : null,
      equityEnd: equities.length ? equities[equities.length - 1] : null,
      pnl,
    }
  }, [decisions])

  return (
    <div className="min-h-screen" style={{ background: '#0B0E11', color: '#EAECEF' }}>
      <HeaderBar
        isLoggedIn={!!user}
        currentPage="faq"
        language={language}
        onLanguageChange={setLanguage}
        user={user}
        onLogout={logout}
        onPageChange={(page) => {
          if (page === 'competition') {
            window.location.href = '/competition'
          } else if (page === 'traders') {
            window.location.href = '/traders'
          } else if (page === 'trader') {
            window.location.href = '/dashboard'
          } else if (page === 'faq') {
            window.location.href = '/faq'
          } else if (page === 'backtest') {
            window.location.href = '/backtest'
          } else if (page === 'strategy') {
            window.location.href = '/strategy'
          } else if (page === 'debate') {
            window.location.href = '/debate'
          }
        }}
      />

      <Container className="py-6 pt-24">
        <div className="mb-6">
          <h1 className="text-3xl font-bold" style={{ color: '#EAECEF' }}>
            AI 模型决策报告
          </h1>
          <p className="mt-2" style={{ color: '#848E9C' }}>
            单独查看 AI 的决策输出（全中文），并统计买卖次数与盈亏（按账户快照估算）。
          </p>
        </div>

        {!user || !token ? (
          <div
            className="rounded-lg p-4"
            style={{ background: '#1E2329', border: '1px solid #2B3139' }}
          >
            请先登录后再查看。
          </div>
        ) : (
          <div className="space-y-6">
            <div
              className="rounded-lg p-4 flex flex-col gap-3"
              style={{ background: '#1E2329', border: '1px solid #2B3139' }}
            >
              <div className="flex flex-wrap items-center gap-3">
                <div className="text-sm" style={{ color: '#B7BDC6' }}>
                  选择交易员
                </div>
                <select
                  className="px-3 py-2 rounded"
                  style={{ background: '#0B0E11', border: '1px solid #2B3139' }}
                  value={effectiveTraderId || ''}
                  onChange={(e) => setSelectedTraderId(e.target.value)}
                >
                  {(traders || []).map((t) => (
                    <option key={t.trader_id} value={t.trader_id}>
                      {t.trader_name}
                    </option>
                  ))}
                </select>
                <button
                  className="ml-auto px-4 py-2 rounded font-semibold"
                  style={{ background: '#F0B90B', color: '#0B0E11' }}
                  onClick={() => window.open('/ai-decision-report', '_blank')}
                >
                  在新窗口打开
                </button>
              </div>

              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <div className="rounded p-3" style={{ background: '#0B0E11', border: '1px solid #2B3139' }}>
                  <div className="text-xs" style={{ color: '#848E9C' }}>总轮次</div>
                  <div className="text-lg font-mono" style={{ color: '#EAECEF' }}>{summary.totalCycles}</div>
                </div>
                <div className="rounded p-3" style={{ background: '#0B0E11', border: '1px solid #2B3139' }}>
                  <div className="text-xs" style={{ color: '#848E9C' }}>成功/失败</div>
                  <div className="text-lg font-mono" style={{ color: '#EAECEF' }}>{summary.successCycles}/{summary.failedCycles}</div>
                </div>
                <div className="rounded p-3" style={{ background: '#0B0E11', border: '1px solid #2B3139' }}>
                  <div className="text-xs" style={{ color: '#848E9C' }}>开仓(多/空)</div>
                  <div className="text-lg font-mono" style={{ color: '#EAECEF' }}>{summary.openCount} ({summary.buyCount}/{summary.sellCount})</div>
                </div>
                <div className="rounded p-3" style={{ background: '#0B0E11', border: '1px solid #2B3139' }}>
                  <div className="text-xs" style={{ color: '#848E9C' }}>平仓次数</div>
                  <div className="text-lg font-mono" style={{ color: '#EAECEF' }}>{summary.closeCount}</div>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                <div className="rounded p-3" style={{ background: '#0B0E11', border: '1px solid #2B3139' }}>
                  <div className="text-xs" style={{ color: '#848E9C' }}>起始权益(估算)</div>
                  <div className="text-lg font-mono" style={{ color: '#EAECEF' }}>{formatNumber(summary.equityStart, 2)}</div>
                </div>
                <div className="rounded p-3" style={{ background: '#0B0E11', border: '1px solid #2B3139' }}>
                  <div className="text-xs" style={{ color: '#848E9C' }}>结束权益(估算)</div>
                  <div className="text-lg font-mono" style={{ color: '#EAECEF' }}>{formatNumber(summary.equityEnd, 2)}</div>
                </div>
                <div className="rounded p-3" style={{ background: '#0B0E11', border: '1px solid #2B3139' }}>
                  <div className="text-xs" style={{ color: '#848E9C' }}>区间盈亏(估算)</div>
                  <div
                    className="text-lg font-mono"
                    style={{ color: (summary.pnl || 0) >= 0 ? '#0ECB81' : '#F6465D' }}
                  >
                    {summary.pnl === null ? '-' : formatNumber(summary.pnl, 2)}
                  </div>
                </div>
              </div>
            </div>

            <div
              className="rounded-lg p-4"
              style={{ background: '#1E2329', border: '1px solid #2B3139' }}
            >
              <div className="flex items-center justify-between">
                <h2 className="text-xl font-bold" style={{ color: '#EAECEF' }}>
                  决策明细
                </h2>
                <div className="text-sm" style={{ color: '#848E9C' }}>
                  {isLoading ? '加载中…' : error ? '加载失败' : `共 ${decisions?.length || 0} 条`}
                </div>
              </div>

              {error ? (
                <div className="mt-4" style={{ color: '#F6465D' }}>
                  获取决策失败，请稍后重试。
                </div>
              ) : (
                <div className="mt-4 space-y-3">
                  {(decisions || []).slice().reverse().slice(0, 50).map((d, idx) => {
                    const parsed = parseDecisionJson(d.decision_json)
                    const actions = Array.isArray(parsed?.decisions) ? parsed.decisions : d.decisions
                    const title = `${d.timestamp} · 第 ${d.cycle_number} 轮 · ${d.success ? '成功' : '失败'}`
                    const raw = d.decision_json || ''
                    return (
                      <div
                        key={`${d.timestamp}-${idx}`}
                        className="rounded p-3"
                        style={{ background: '#0B0E11', border: '1px solid #2B3139' }}
                      >
                        <div className="flex items-center justify-between gap-3">
                          <div className="text-sm font-semibold" style={{ color: '#EAECEF' }}>
                            {title}
                          </div>
                          <div className="text-xs" style={{ color: '#848E9C' }}>
                            候选币：{(d.candidate_coins || []).slice(0, 10).join(', ') || '-'}
                          </div>
                        </div>

                        <div className="mt-2 flex flex-wrap gap-2">
                          <button
                            className="px-3 py-1.5 rounded text-sm font-semibold"
                            style={{ background: '#1E2329', border: '1px solid #2B3139', color: '#EAECEF' }}
                            onClick={async () => {
                              try {
                                await copyToClipboard(raw)
                                alert('已复制本轮决策 JSON')
                              } catch {
                                alert('复制失败，请检查浏览器权限')
                              }
                            }}
                          >
                            复制决策JSON
                          </button>
                          <button
                            className="px-3 py-1.5 rounded text-sm font-semibold"
                            style={{ background: '#1E2329', border: '1px solid #2B3139', color: '#EAECEF' }}
                            onClick={() => {
                              const safeTs = (d.timestamp || '').replace(/[:\\/]/g, '-')
                              downloadText(raw, `decision_${d.cycle_number}_${safeTs}.json`)
                            }}
                          >
                            下载JSON
                          </button>
                        </div>
                        <div className="mt-2 text-sm" style={{ color: '#B7BDC6' }}>
                          {(actions || []).map((a: any, i: number) => {
                            const act = (a.action || '').toLowerCase()
                            const side = act === 'open_long' ? '开多' : act === 'open_short' ? '开空' : act === 'close_long' ? '平多' : act === 'close_short' ? '平空' : act === 'hold' ? '持有' : '等待'
                            const sym = a.symbol || '-'
                            const lev = a.leverage ? `${a.leverage}x` : '-'
                            const reason = a.reasoning ? `；原因：${a.reasoning}` : ''
                            return (
                              <div key={i} className="mt-1">
                                {side} {sym}（杠杆 {lev}）{reason}
                              </div>
                            )
                          })}
                          {!actions || actions.length === 0 ? <div>无有效决策</div> : null}
                        </div>
                        {d.error_message ? (
                          <div className="mt-2 text-sm" style={{ color: '#F6465D' }}>
                            错误：{d.error_message}
                          </div>
                        ) : null}
                      </div>
                    )
                  })}
                </div>
              )}
            </div>

            <div className="text-xs" style={{ color: '#848E9C' }}>
              说明：盈亏为基于每轮账户快照(total_balance + unrealized_profit)的估算值，仅用于快速统计。
            </div>
          </div>
        )}
      </Container>
    </div>
  )
}
