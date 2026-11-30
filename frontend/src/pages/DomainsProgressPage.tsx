import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Layers,
  PlayCircle,
  RefreshCw,
  Sparkles,
} from 'lucide-react'
import { apiFetch } from '../api/client'

interface UncrawledItem {
  id: number
  ten: string
  so_hieu?: string
  nam?: number
  trang_thai: string
  error_message?: string
}

interface CrawledItem {
  id: number
  ten: string
  so_hieu?: string
  nam?: number
  document_id?: number
}

interface DomainProgress {
  linh_vuc: string
  total: number
  crawled: number
  pending: number
  failed: number
  remaining: number
  percent: number
  total_articles: number
  uncrawled_items: UncrawledItem[]
  crawled_items: CrawledItem[]
}

interface ProgressResponse {
  overall: {
    total: number
    crawled: number
    remaining: number
    percent: number
    total_domains: number
    completed_domains: number
  }
  coverage_audit?: {
    source: string
    sitemap_central_urls_scanned: number
    total_law_urls_in_sitemaps: number
    excluded_english_vbpqta_urls: number
    unique_vietnamese_law_groups_1995_2026: number
    verified_active_vietnamese_laws: number
    excluded_expired_laws_count: number
    excluded_unparseable_or_404_count: number
    active_coverage_percent_on_vbpl: number
  } | null
  domains: DomainProgress[]
}

export default function DomainsProgressPage() {
  const [data, setData] = useState<ProgressResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [crawlingDomain, setCrawlingDomain] = useState<string | null>(null)
  const [expandedDomains, setExpandedDomains] = useState<Record<string, boolean>>({})
  const [filterMode, setFilterMode] = useState<'all' | 'incomplete' | 'complete'>('all')
  const navigate = useNavigate()

  const load = async () => {
    setLoading(true)
    try {
      const res = await apiFetch<ProgressResponse>('/api/catalog/domains-progress')
      setData(res)
    } catch (e: any) {
      alert(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [])

  const toggleExpand = (domain: string) => {
    setExpandedDomains((prev) => ({ ...prev, [domain]: !prev[domain] }))
  }

  const crawlDomainMissing = async (domain: DomainProgress) => {
    const ids = domain.uncrawled_items.map((it) => it.id)
    if (ids.length === 0) return
    setCrawlingDomain(domain.linh_vuc)
    try {
      const job = await apiFetch('/api/jobs', {
        method: 'POST',
        body: JSON.stringify({
          ten_job: `Hoàn thiện lĩnh vực "${domain.linh_vuc}" (${ids.length} luật chưa crawl)`,
          loai_job: 'crawl',
          source: 'vbpl',
          scope_mode: 'selected',
          catalog_ids: ids,
          detail_mode: 'full',
          do_clean: true,
          do_label_rule: true,
          do_label_llm: false,
          do_index: true,
          overwrite: false,
          rate_limit_rps: 1.5,
        }),
      })
      navigate(`/admin/jobs?jobId=${job.id}`)
    } catch (e: any) {
      alert(e.message)
    } finally {
      setCrawlingDomain(null)
    }
  }

  const crawlAllMissing = async () => {
    if (!data) return
    const allMissingIds = data.domains.flatMap((d) => d.uncrawled_items.map((i) => i.id))
    if (allMissingIds.length === 0) return
    if (!confirm(`Khởi chạy Job crawl hoàn thiện toàn bộ ${allMissingIds.length} văn bản luật chưa crawl?`)) {
      return
    }
    setCrawlingDomain('__ALL__')
    try {
      const job = await apiFetch('/api/jobs', {
        method: 'POST',
        body: JSON.stringify({
          ten_job: `Hoàn thiện toàn bộ hệ thống pháp luật VN (${allMissingIds.length} luật chưa crawl)`,
          loai_job: 'crawl',
          source: 'vbpl',
          scope_mode: 'selected',
          catalog_ids: allMissingIds,
          detail_mode: 'full',
          do_clean: true,
          do_label_rule: true,
          do_label_llm: false,
          do_index: true,
          overwrite: false,
          rate_limit_rps: 1.5,
        }),
      })
      navigate(`/admin/jobs?jobId=${job.id}`)
    } catch (e: any) {
      alert(e.message)
    } finally {
      setCrawlingDomain(null)
    }
  }

  if (loading && !data) {
    return <div className="p-8 text-center text-slate-500">Đang tải thống kê tiến độ lĩnh vực...</div>
  }

  const overall = data?.overall
  const filteredDomains = (data?.domains || []).filter((d) => {
    if (filterMode === 'incomplete') return d.remaining > 0
    if (filterMode === 'complete') return d.remaining === 0
    return true
  })

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
            <Layers className="w-6 h-6 text-blue-600" />
            Danh mục Lĩnh vực & Tiến độ Phủ sóng Luật VN
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Theo dõi tỷ lệ % dữ liệu đã crawl theo từng lĩnh vực pháp luật, xem các luật chưa crawl và bấm crawl hoàn thiện ngay.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={load}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white text-sm text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="w-4 h-4" /> Làm mới
          </button>
          {overall && overall.remaining > 0 && (
            <button
              onClick={crawlAllMissing}
              disabled={crawlingDomain !== null}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 text-white text-sm font-medium hover:bg-blue-700 disabled:opacity-50 shadow-sm"
            >
              <Sparkles className="w-4 h-4" />
              {crawlingDomain === '__ALL__'
                ? 'Đang tạo Job...'
                : `Crawl hoàn thiện tất cả (${overall.remaining} luật)`}
            </button>
          )}
        </div>
      </div>

      {/* Overall Summary Card */}
      {overall && (
        <div className="bg-gradient-to-r from-slate-900 to-blue-950 text-white rounded-2xl p-6 shadow-md">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <div className="text-xs uppercase tracking-wider text-blue-200 font-semibold">
                Tiến độ phủ sóng toàn bộ hệ thống pháp luật Việt Nam
              </div>
              <div className="mt-1 flex items-baseline gap-3">
                <span className="text-4xl font-extrabold text-amber-300">{overall.percent}%</span>
                <span className="text-sm text-slate-200">
                  ({overall.crawled} / {overall.total} văn bản đã crawl • còn {overall.remaining} chưa crawl)
                </span>
              </div>
            </div>
            <div className="flex gap-4 text-center">
              <div className="bg-white/10 rounded-xl px-4 py-2.5">
                <div className="text-xl font-bold">{overall.total_domains}</div>
                <div className="text-[11px] text-blue-200">Tổng lĩnh vực</div>
              </div>
              <div className="bg-emerald-500/20 border border-emerald-400/30 rounded-xl px-4 py-2.5">
                <div className="text-xl font-bold text-emerald-300">{overall.completed_domains}</div>
                <div className="text-[11px] text-emerald-200">Đã hoàn thành 100%</div>
              </div>
              <div className="bg-amber-500/20 border border-amber-400/30 rounded-xl px-4 py-2.5">
                <div className="text-xl font-bold text-amber-300">{overall.remaining}</div>
                <div className="text-[11px] text-amber-200">Văn bản chưa crawl</div>
              </div>
            </div>
          </div>
          <div className="mt-4 w-full bg-white/15 h-3 rounded-full overflow-hidden">
            <div
              className="bg-gradient-to-r from-amber-400 to-emerald-400 h-full transition-all duration-500"
              style={{ width: `${overall.percent}%` }}
            />
          </div>

          {data?.coverage_audit && (
            <div className="mt-4 pt-3.5 border-t border-white/15 flex flex-wrap items-center justify-between gap-2 text-xs text-blue-100">
              <span>
                <strong>Kiểm chứng độ bao phủ ({data.coverage_audit.source}):</strong> Đã quét{' '}
                <strong>{data.coverage_audit.sitemap_central_urls_scanned.toLocaleString()}</strong> URL Trung ương →{' '}
                <strong>{data.coverage_audit.unique_vietnamese_law_groups_1995_2026}</strong> nhóm luật tiếng Việt (bỏ{' '}
                {data.coverage_audit.excluded_english_vbpqta_urls} bản dịch tiếng Anh &{' '}
                {data.coverage_audit.excluded_expired_laws_count} luật hết hiệu lực) →{' '}
                <strong className="text-emerald-300">
                  {data.coverage_audit.verified_active_vietnamese_laws} luật còn hiệu lực ({data.coverage_audit.active_coverage_percent_on_vbpl}%)
                </strong>
                .
              </span>
            </div>
          )}
        </div>
      )}

      {/* Filter Pills */}
      <div className="flex items-center gap-2">
        {[
          { id: 'all', label: `Tất cả lĩnh vực (${data?.domains.length || 0})` },
          {
            id: 'incomplete',
            label: `Chưa hoàn thiện (${(data?.domains || []).filter((d) => d.remaining > 0).length})`,
          },
          {
            id: 'complete',
            label: `Đã hoàn thành 100% (${(data?.domains || []).filter((d) => d.remaining === 0).length})`,
          },
        ].map((f) => (
          <button
            key={f.id}
            onClick={() => setFilterMode(f.id as any)}
            className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold transition border ${
              filterMode === f.id
                ? 'bg-blue-600 text-white border-blue-600'
                : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>

      {/* Domain Cards Grid */}
      <div className="grid md:grid-cols-2 gap-5">
        {filteredDomains.map((d) => {
          const isComplete = d.remaining === 0
          const isExpanded = !!expandedDomains[d.linh_vuc]

          return (
            <div
              key={d.linh_vuc}
              className={`bg-white rounded-xl border shadow-sm overflow-hidden flex flex-col ${
                isComplete ? 'border-emerald-200' : 'border-slate-200'
              }`}
            >
              <div className="p-5 space-y-4">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h2 className="font-bold text-base text-slate-900">{d.linh_vuc}</h2>
                    <p className="text-xs text-slate-500 mt-0.5">
                      Tổng {d.total} văn bản • Đã thu thập {d.total_articles} Điều luật
                    </p>
                  </div>
                  {isComplete ? (
                    <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-100 text-emerald-700 text-xs font-bold shrink-0">
                      <CheckCircle2 className="w-3.5 h-3.5" /> 100% Hoàn thành
                    </span>
                  ) : (
                    <span className="px-2.5 py-1 rounded-full bg-amber-100 text-amber-800 text-xs font-bold shrink-0">
                      Còn {d.remaining} chưa crawl
                    </span>
                  )}
                </div>

                {/* Progress Bar */}
                <div>
                  <div className="flex justify-between text-xs font-semibold mb-1.5">
                    <span className="text-slate-600">
                      Đã crawl: <strong className="text-emerald-700">{d.crawled}</strong> / {d.total}
                    </span>
                    <span className={isComplete ? 'text-emerald-600' : 'text-blue-700'}>
                      {d.percent}%
                    </span>
                  </div>
                  <div className="w-full bg-slate-100 h-2.5 rounded-full overflow-hidden">
                    <div
                      className={`h-full transition-all duration-500 ${
                        isComplete ? 'bg-emerald-500' : 'bg-blue-600'
                      }`}
                      style={{ width: `${d.percent}%` }}
                    />
                  </div>
                </div>

                {/* Mini Stats */}
                <div className="grid grid-cols-3 gap-2 text-center text-xs">
                  <div className="bg-emerald-50 rounded-lg py-1.5 border border-emerald-100">
                    <div className="font-bold text-emerald-700">{d.crawled}</div>
                    <div className="text-[11px] text-emerald-600">Đã crawl</div>
                  </div>
                  <div className="bg-slate-50 rounded-lg py-1.5 border border-slate-200">
                    <div className="font-bold text-slate-800">{d.pending}</div>
                    <div className="text-[11px] text-slate-500">Chưa crawl</div>
                  </div>
                  <div className="bg-red-50/70 rounded-lg py-1.5 border border-red-100">
                    <div className="font-bold text-red-600">{d.failed}</div>
                    <div className="text-[11px] text-red-500">Lỗi</div>
                  </div>
                </div>

                {/* Actions */}
                <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                  <button
                    onClick={() => toggleExpand(d.linh_vuc)}
                    className="inline-flex items-center gap-1 text-xs font-medium text-slate-600 hover:text-blue-600"
                  >
                    {isExpanded ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                    {d.remaining > 0
                      ? `Xem ${d.remaining} mục chưa crawl`
                      : `Xem ${d.crawled} văn bản đã crawl`}
                  </button>

                  {d.remaining > 0 ? (
                    <button
                      onClick={() => crawlDomainMissing(d)}
                      disabled={crawlingDomain !== null}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold disabled:opacity-50 transition shadow-sm"
                    >
                      <PlayCircle className="w-3.5 h-3.5" />
                      {crawlingDomain === d.linh_vuc
                        ? 'Đang khởi chạy...'
                        : `Crawl hoàn thiện (${d.remaining})`}
                    </button>
                  ) : (
                    <Link
                      to="/admin/data"
                      className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-700 hover:underline"
                    >
                      Xem dữ liệu →
                    </Link>
                  )}
                </div>
              </div>

              {/* Expandable Uncrawled / Crawled List */}
              {isExpanded && (
                <div className="border-t border-slate-200 bg-slate-50/80 p-4 max-h-64 overflow-y-auto space-y-2">
                  {d.uncrawled_items.length > 0 ? (
                    <>
                      <div className="text-[11px] font-bold uppercase text-amber-800">
                        Danh sách chưa crawl ({d.uncrawled_items.length}):
                      </div>
                      <div className="divide-y divide-slate-200/70 bg-white rounded-lg border border-slate-200">
                        {d.uncrawled_items.map((item) => (
                          <div key={item.id} className="px-3 py-2 text-xs flex items-center justify-between gap-2">
                            <div className="min-w-0">
                              <div className="font-medium text-slate-800 truncate">{item.ten}</div>
                              <div className="text-[11px] text-slate-400">
                                {item.so_hieu || '—'} {item.nam ? `• ${item.nam}` : ''}
                              </div>
                            </div>
                            {item.trang_thai === 'loi' || item.trang_thai === 'not_found' ? (
                              <span className="inline-flex items-center gap-1 text-[10px] px-2 py-0.5 rounded bg-red-100 text-red-700 shrink-0">
                                <AlertCircle className="w-3 h-3" /> Lỗi
                              </span>
                            ) : (
                              <span className="text-[10px] px-2 py-0.5 rounded bg-slate-100 text-slate-600 shrink-0">
                                Chưa crawl
                              </span>
                            )}
                          </div>
                        ))}
                      </div>
                    </>
                  ) : (
                    <>
                      <div className="text-[11px] font-bold uppercase text-emerald-800">
                        Tất cả văn bản đã crawl ({d.crawled_items.length}):
                      </div>
                      <div className="divide-y divide-slate-200/70 bg-white rounded-lg border border-slate-200">
                        {d.crawled_items.map((item) => (
                          <div key={item.id} className="px-3 py-2 text-xs flex items-center justify-between gap-2">
                            <span className="font-medium text-slate-800 truncate">{item.ten}</span>
                            {item.document_id && (
                              <Link
                                to={`/admin/data?docId=${item.document_id}`}
                                className="text-blue-600 hover:underline shrink-0 font-medium"
                              >
                                Xem
                              </Link>
                            )}
                          </div>
                        ))}
                      </div>
                    </>
                  )}
                </div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}
