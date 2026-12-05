import {
  BookOpen,
  Calendar,
  Clock,
  ExternalLink,
  FileText,
  Filter,
  Loader2,
  MessageSquare,
  RefreshCw,
  Search,
  Sparkles,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import LegalFormModal from '../components/LegalFormModal'
import PaginationBar from '../components/PaginationBar'
import PublicLayout from '../components/PublicLayout'
import { prefetchLegalUpdateDetail } from './LegalUpdateDetailPage'

const UPDATES_LIST_CACHE = new Map<string, UpdatesResponse>()

interface LegalUpdateItem {
  id: number
  so_hieu: string | null
  ten: string
  loai_van_ban: string
  co_quan_ban_hanh: string | null
  ngay_ban_hanh: string | null
  ngay_hieu_luc: string | null
  tinh_trang_hieu_luc: string
  linh_vuc: string
  nam: number | null
  so_dieu: number
  quality_score: number
  nguon: string | null
  url: string | null
  crawled_at: string | null
  badge: 'new' | 'upcoming' | 'draft' | 'effective'
}

interface UpdatesResponse {
  items: LegalUpdateItem[]
  total: number
  page: number
  page_size: number
  total_pages: number
  stats: {
    total_docs: number
    new_recent: number
    upcoming_count: number
    draft_count: number
    last_synced_at: string | null
  }
  facets: {
    domains: string[]
    types: string[]
  }
}

const CATEGORIES = [
  { key: 'all', label: 'Tất cả văn bản' },
  { key: 'new_issued', label: 'Mới ban hành (2025–2026)' },
  { key: 'upcoming', label: 'Sắp có hiệu lực' },
  { key: 'draft', label: 'Dự thảo lấy ý kiến' },
  { key: 'effective', label: 'Đang có hiệu lực' },
]

function formatSyncTime(iso: string | null): string {
  if (!iso) return 'Đang đồng bộ'
  try {
    return new Date(iso).toLocaleString('vi-VN', {
      hour: '2-digit',
      minute: '2-digit',
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
    })
  } catch {
    return iso
  }
}

export default function LegalUpdatesPage() {
  const navigate = useNavigate()
  const [data, setData] = useState<UpdatesResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [category, setCategory] = useState('all')
  const [linhVuc, setLinhVuc] = useState('')
  const [loaiVanBan, setLoaiVanBan] = useState('')
  const [sort, setSort] = useState('newest')
  const [q, setQ] = useState('')
  const [debouncedQ, setDebouncedQ] = useState('')
  const [page, setPage] = useState(1)
  const [showFormModal, setShowFormModal] = useState(false)

  useEffect(() => {
    const t = setTimeout(() => {
      setDebouncedQ(q)
      setPage(1)
    }, 300)
    return () => clearTimeout(t)
  }, [q])

  const loadUpdates = async (forceRefresh = false) => {
    const params = new URLSearchParams({
      page: String(page),
      page_size: '12',
      category,
      sort,
    })
    if (linhVuc) params.set('linh_vuc', linhVuc)
    if (loaiVanBan) params.set('loai_van_ban', loaiVanBan)
    if (debouncedQ.trim()) params.set('q', debouncedQ.trim())
    const cacheKey = params.toString()

    if (!forceRefresh && UPDATES_LIST_CACHE.has(cacheKey)) {
      setData(UPDATES_LIST_CACHE.get(cacheKey)!)
      setLoading(false)
      return
    }

    setLoading(true)
    try {
      const resp = await fetch(`/api/public/updates?${cacheKey}`)
      if (resp.ok) {
        const json: UpdatesResponse = await resp.json()
        UPDATES_LIST_CACHE.set(cacheKey, json)
        setData(json)
      }
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadUpdates()
  }, [page, category, linhVuc, loaiVanBan, sort, debouncedQ])

  const stats = data?.stats
  const badgeStyle = (badge: LegalUpdateItem['badge']) => {
    if (badge === 'draft') return { text: 'Dự thảo', cls: 'bg-purple-50 text-purple-700 border-purple-200' }
    if (badge === 'upcoming') return { text: 'Sắp có hiệu lực', cls: 'bg-amber-50 text-amber-800 border-amber-200' }
    if (badge === 'new') return { text: 'Mới ban hành', cls: 'bg-blue-50 text-blue-700 border-blue-200' }
    return { text: 'Còn hiệu lực', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' }
  }

  return (
    <PublicLayout
      title="Bản tin & Văn bản Pháp luật mới"
      subtitle="Liên tục cập nhật Luật, Nghị định, Thông tư và Dự thảo mới nhất từ Cổng TTĐT Chính phủ & VBPL"
      onOpenFormModal={() => setShowFormModal(true)}
    >
      {/* Hero Banner giữ core màu Blue-Indigo của LegalVN */}
      <section className="relative overflow-hidden rounded-2xl bg-gradient-to-r from-blue-600 via-blue-700 to-indigo-700 text-white p-6 shadow-md shadow-blue-900/10">
        <div className="relative z-10 flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1.5 max-w-2xl">
            <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-white/15 backdrop-blur-sm text-[11px] font-semibold">
              <Sparkles className="w-3.5 h-3.5 text-amber-300" />
              Đồng bộ tự động theo lịch định kỳ • Cập nhật: {formatSyncTime(stats?.last_synced_at ?? null)}
            </div>
            <h2 className="text-xl sm:text-2xl font-extrabold tracking-tight">
              Cập nhật Văn bản Pháp luật Việt Nam mới nhất
            </h2>
            <p className="text-xs sm:text-sm text-blue-100">
              Tra cứu nhanh các bộ luật mới ban hành, văn bản sắp có hiệu lực và dự thảo đang lấy ý kiến. Mở đọc nguyên văn hoặc hỏi AI chỉ với 1 chạm.
            </p>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 w-full lg:w-auto">
            {[
              { label: 'Tổng kho luật', value: stats?.total_docs ?? 0 },
              { label: 'Mới 2025–2026', value: stats?.new_recent ?? 0 },
              { label: 'Sắp hiệu lực', value: stats?.upcoming_count ?? 0 },
              { label: 'Dự thảo', value: stats?.draft_count ?? 0 },
            ].map((s, idx) => (
              <div
                key={idx}
                className="bg-white/12 backdrop-blur-sm border border-white/15 rounded-xl px-3.5 py-2.5 text-center min-w-[96px]"
              >
                <div className="text-lg sm:text-xl font-extrabold">{s.value.toLocaleString('vi-VN')}</div>
                <div className="text-[11px] text-blue-100">{s.label}</div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Thanh lọc + tìm kiếm */}
      <section className="bg-white rounded-2xl border border-slate-200/90 p-4 shadow-sm space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          {CATEGORIES.map((c) => (
            <button
              key={c.key}
              type="button"
              onClick={() => {
                setCategory(c.key)
                setPage(1)
              }}
              className={`px-3.5 py-1.5 rounded-xl text-xs font-semibold transition ${
                category === c.key
                  ? 'bg-blue-600 text-white shadow-sm shadow-blue-600/20'
                  : 'bg-slate-100 text-slate-700 hover:bg-slate-200/80'
              }`}
            >
              {c.label}
            </button>
          ))}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-12 gap-2.5 pt-1">
          <div className="md:col-span-5 relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Tìm theo tên văn bản, số hiệu (vd: 168/2024, Đất đai)..."
              className="w-full pl-9 pr-3 py-2 text-sm border border-slate-200 rounded-xl bg-slate-50/70 focus:bg-white focus:border-blue-500 focus:outline-none transition"
            />
          </div>

          <div className="md:col-span-3">
            <select
              value={linhVuc}
              onChange={(e) => {
                setLinhVuc(e.target.value)
                setPage(1)
              }}
              className="w-full px-3 py-2 text-xs sm:text-sm border border-slate-200 rounded-xl bg-white focus:border-blue-500 focus:outline-none"
            >
              <option value="">Tất cả lĩnh vực</option>
              {(data?.facets.domains || []).map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-2">
            <select
              value={loaiVanBan}
              onChange={(e) => {
                setLoaiVanBan(e.target.value)
                setPage(1)
              }}
              className="w-full px-3 py-2 text-xs sm:text-sm border border-slate-200 rounded-xl bg-white focus:border-blue-500 focus:outline-none"
            >
              <option value="">Loại văn bản</option>
              {(data?.facets.types || []).map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-2 flex gap-1.5">
            <select
              value={sort}
              onChange={(e) => {
                setSort(e.target.value)
                setPage(1)
              }}
              className="flex-1 px-2.5 py-2 text-xs sm:text-sm border border-slate-200 rounded-xl bg-white focus:border-blue-500 focus:outline-none"
            >
              <option value="newest">Mới ban hành</option>
              <option value="effective_date">Ngày hiệu lực</option>
              <option value="crawled_at">Mới đồng bộ</option>
            </select>
            <button
              type="button"
              onClick={() => loadUpdates(true)}
              title="Làm mới danh sách"
              className="p-2 rounded-xl border border-slate-200 bg-white text-slate-600 hover:text-blue-600 hover:bg-blue-50 transition"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            </button>
          </div>
        </div>
      </section>

      {/* Danh sách thẻ văn bản hiện đại */}
      {loading && !data ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-14 text-center text-slate-500 flex flex-col items-center gap-2">
          <Loader2 className="w-6 h-6 animate-spin text-blue-600" />
          <span className="text-sm">Đang tải bản tin văn bản pháp luật mới...</span>
        </div>
      ) : (data?.items || []).length === 0 ? (
        <div className="bg-white rounded-2xl border border-dashed border-slate-300 p-12 text-center space-y-2">
          <Filter className="w-8 h-8 text-slate-300 mx-auto" />
          <div className="text-sm font-semibold text-slate-700">Không tìm thấy văn bản phù hợp</div>
          <p className="text-xs text-slate-500">Thử thay đổi bộ lọc lĩnh vực hoặc từ khóa tìm kiếm khác.</p>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {(data?.items || []).map((doc) => {
              const b = badgeStyle(doc.badge)
              return (
                <article
                  key={doc.id}
                  onMouseEnter={() => prefetchLegalUpdateDetail(doc.id)}
                  onClick={() => navigate(`/updates/${doc.id}`)}
                  className="group cursor-pointer bg-white rounded-2xl border border-slate-200/90 hover:border-blue-300 hover:shadow-md hover:shadow-blue-900/5 p-5 flex flex-col justify-between gap-4 transition-all duration-150"
                >
                  <div className="space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold border ${b.cls}`}>
                          {b.text}
                        </span>
                        <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-slate-100 text-slate-600">
                          {doc.loai_van_ban}
                        </span>
                        {doc.so_hieu && (
                          <span className="px-2 py-0.5 rounded-md text-[11px] font-mono font-semibold bg-blue-50/70 text-blue-700">
                            {doc.so_hieu}
                          </span>
                        )}
                      </div>
                      {doc.so_dieu > 0 && (
                        <span className="text-[11px] font-medium text-slate-400">
                          {doc.so_dieu} Điều
                        </span>
                      )}
                    </div>

                    <h3 className="text-sm sm:text-[15px] font-bold text-slate-900 group-hover:text-blue-700 transition leading-snug line-clamp-2">
                      {doc.ten}
                    </h3>

                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
                      <span className="inline-flex items-center gap-1">
                        <FileText className="w-3.5 h-3.5 text-slate-400" />
                        {doc.linh_vuc}
                      </span>
                      {doc.ngay_ban_hanh && (
                        <span className="inline-flex items-center gap-1">
                          <Calendar className="w-3.5 h-3.5 text-slate-400" />
                          Ban hành: {doc.ngay_ban_hanh}
                        </span>
                      )}
                      {doc.ngay_hieu_luc && (
                        <span className="inline-flex items-center gap-1">
                          <Clock className="w-3.5 h-3.5 text-slate-400" />
                          Hiệu lực: {doc.ngay_hieu_luc}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-slate-100">
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation()
                          navigate(`/updates/${doc.id}`)
                        }}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-50 hover:bg-blue-100 text-blue-700 text-xs font-semibold transition"
                      >
                        <BookOpen className="w-3.5 h-3.5" />
                        Xem chi tiết
                      </button>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation()
                          navigate(`/?q=${encodeURIComponent(`Tóm tắt những điểm mới đáng chú ý của ${doc.so_hieu || doc.ten}?`)}`)
                        }}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200/80 text-slate-700 text-xs font-semibold transition"
                      >
                        <MessageSquare className="w-3.5 h-3.5" />
                        Hỏi AI
                      </button>
                    </div>

                    {doc.url && (
                      <a
                        href={doc.url}
                        target="_blank"
                        rel="noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-400 hover:text-blue-600 transition"
                      >
                        Nguồn gốc
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    )}
                  </div>
                </article>
              )
            })}
          </div>

          <div className="bg-white rounded-2xl border border-slate-200/90 px-4 py-3 shadow-sm">
            <PaginationBar
              page={data?.page || 1}
              totalPages={data?.total_pages || 1}
              totalItems={data?.total || 0}
              pageSize={data?.page_size || 12}
              itemLabel="văn bản"
              onPageChange={(next) => {
                setPage(next)
                window.scrollTo({ top: 0, behavior: 'smooth' })
              }}
            />
          </div>
        </div>
      )}

      <LegalFormModal open={showFormModal} onClose={() => setShowFormModal(false)} />
    </PublicLayout>
  )
}
