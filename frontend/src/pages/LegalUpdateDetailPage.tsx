import {
  ArrowLeft,
  BookOpen,
  Building2,
  Calendar,
  ChevronDown,
  ChevronUp,
  Clock,
  ExternalLink,
  FileText,
  Loader2,
  MessageSquare,
  Search,
  Sparkles,
  Tag,
} from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import LegalDocumentViewerModal from '../components/LegalDocumentViewerModal'
import LegalFormModal from '../components/LegalFormModal'
import PublicTopBar from '../components/PublicTopBar'

export interface LegalUpdateDetailPayload {
  document: {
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
    quality_score: number
    nguon: string | null
    url: string | null
  }
  overview: {
    total_chapters: number
    total_articles: number
    is_scanned_pdf?: boolean
    inline_pdf_url?: string
    scope_summary: string
    subject_summary: string
    highlights: { dieu: string; excerpt: string }[]
    keywords: string[]
  }
  chapters: { so_thu_tu: string; tieu_de: string; label: string }[]
  articles: { id: number; so_thu_tu: string; tieu_de: string; noi_dung: string; chuong: string }[]
  related: { id: number; so_hieu: string | null; ten: string; nam: number | null; loai_van_ban: string }[]
}

// Client-side Memory Cache (mở lại hoặc hover prefetch = 0ms)
const DETAIL_CLIENT_CACHE = new Map<number, LegalUpdateDetailPayload>()

export async function prefetchLegalUpdateDetail(docId: number): Promise<void> {
  if (DETAIL_CLIENT_CACHE.has(docId)) return
  try {
    const resp = await fetch(`/api/public/updates/${docId}`)
    if (resp.ok) {
      DETAIL_CLIENT_CACHE.set(docId, await resp.json())
    }
  } catch {
    // ignore prefetch errors
  }
}

export default function LegalUpdateDetailPage() {
  const { docId } = useParams()
  const numericId = Number(docId || 0)
  const navigate = useNavigate()

  const [data, setData] = useState<LegalUpdateDetailPayload | null>(() =>
    numericId ? DETAIL_CLIENT_CACHE.get(numericId) || null : null
  )
  const [loading, setLoading] = useState(!data)
  const [error, setError] = useState('')
  const [searchArt, setSearchArt] = useState('')
  const [selectedChapter, setSelectedChapter] = useState('')
  const [expandedArticles, setExpandedArticles] = useState<Record<number, boolean>>({})
  const [showAllArticles, setShowAllArticles] = useState(false)
  const [showPdfModal, setShowPdfModal] = useState(false)
  const [showFormModal, setShowFormModal] = useState(false)

  useEffect(() => {
    if (!numericId) return
    const cached = DETAIL_CLIENT_CACHE.get(numericId)
    if (cached) {
      setData(cached)
      setLoading(false)
      setError('')
      return
    }
    let cancelled = false
    setLoading(true)
    setError('')
    fetch(`/api/public/updates/${numericId}`)
      .then(async (resp) => {
        if (!resp.ok) throw new Error('Không tìm thấy văn bản pháp luật này.')
        return resp.json()
      })
      .then((json: LegalUpdateDetailPayload) => {
        if (cancelled) return
        DETAIL_CLIENT_CACHE.set(numericId, json)
        setData(json)
      })
      .catch((e: any) => {
        if (!cancelled) setError(e.message || 'Lỗi tải chi tiết văn bản')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [numericId])

  const filteredArticles = useMemo(() => {
    const list = data?.articles || []
    const kw = searchArt.trim().toLowerCase()
    return list.filter((a) => {
      if (selectedChapter && a.chuong !== selectedChapter) return false
      if (!kw) return true
      return (
        `điều ${a.so_thu_tu}`.includes(kw) ||
        a.tieu_de.toLowerCase().includes(kw) ||
        a.noi_dung.toLowerCase().includes(kw)
      )
    })
  }, [data?.articles, searchArt, selectedChapter])

  const visibleArticles = showAllArticles || searchArt.trim() || selectedChapter
    ? filteredArticles
    : filteredArticles.slice(0, 12)

  return (
    <div className="min-h-screen bg-slate-50/90 flex flex-col text-slate-900">
      <PublicTopBar onOpenFormModal={() => setShowFormModal(true)} />

      <main className="flex-1 max-w-6xl w-full mx-auto px-4 sm:px-6 py-5 space-y-5">
        <div className="flex items-center justify-between gap-2">
          <Link
            to="/updates"
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-blue-700 transition"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            Quay lại Bản tin Pháp luật mới
          </Link>
        </div>

        {loading ? (
          <div className="bg-white rounded-2xl border border-slate-200 p-14 text-center text-slate-500 flex flex-col items-center gap-2">
            <Loader2 className="w-6 h-6 animate-spin text-blue-600" />
            <span className="text-sm">Đang tải tóm tắt văn bản pháp luật...</span>
          </div>
        ) : error || !data ? (
          <div className="bg-white rounded-2xl border border-red-200 p-8 text-center text-red-700 text-sm">
            {error || 'Không tìm thấy văn bản.'}
          </div>
        ) : (
          <>
            {/* Header Card: Tiêu đề + Thông tin cốt lõi + Nút hành động */}
            <section className="bg-white rounded-2xl border border-slate-200/90 p-5 sm:p-6 shadow-sm space-y-4">
              <div className="flex flex-wrap items-center gap-2">
                <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-blue-50 text-blue-700 border border-blue-200">
                  {data.document.loai_van_ban}
                </span>
                {data.document.so_hieu && (
                  <span className="px-2.5 py-0.5 rounded-md text-xs font-mono font-bold bg-slate-100 text-slate-800">
                    {data.document.so_hieu}
                  </span>
                )}
                <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                  {data.document.tinh_trang_hieu_luc}
                </span>
                <span className="px-2.5 py-0.5 rounded-full text-xs font-medium bg-indigo-50 text-indigo-700">
                  {data.document.linh_vuc}
                </span>
              </div>

              <h1 className="text-xl sm:text-2xl font-extrabold text-slate-900 leading-snug">
                {data.document.ten}
              </h1>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-1">
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/80">
                  <div className="text-[11px] text-slate-400 flex items-center gap-1">
                    <Building2 className="w-3.5 h-3.5" /> Cơ quan ban hành
                  </div>
                  <div className="text-xs font-bold text-slate-800 mt-1 truncate">
                    {data.document.co_quan_ban_hanh || 'Cơ quan Nhà nước'}
                  </div>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/80">
                  <div className="text-[11px] text-slate-400 flex items-center gap-1">
                    <Calendar className="w-3.5 h-3.5" /> Ngày ban hành
                  </div>
                  <div className="text-xs font-bold text-slate-800 mt-1">
                    {data.document.ngay_ban_hanh || (data.document.nam ? `Năm ${data.document.nam}` : 'Đang cập nhật')}
                  </div>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/80">
                  <div className="text-[11px] text-slate-400 flex items-center gap-1">
                    <Clock className="w-3.5 h-3.5" /> Ngày hiệu lực
                  </div>
                  <div className="text-xs font-bold text-blue-700 mt-1">
                    {data.document.ngay_hieu_luc || 'Theo quy định trong văn bản'}
                  </div>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/80">
                  <div className="text-[11px] text-slate-400 flex items-center gap-1">
                    <FileText className="w-3.5 h-3.5" /> Cấu trúc văn bản
                  </div>
                  <div className="text-xs font-bold text-slate-800 mt-1">
                    {data.overview.total_chapters > 0 ? `${data.overview.total_chapters} Chương • ` : ''}
                    {data.overview.total_articles} Điều
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() =>
                    navigate(
                      `/?q=${encodeURIComponent(`Tóm tắt những quy định quan trọng nhất của ${data.document.so_hieu || data.document.ten}?`)}`
                    )
                  }
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold shadow-sm shadow-blue-600/20 transition"
                >
                  <MessageSquare className="w-3.5 h-3.5" />
                  Hỏi AI giải thích dễ hiểu
                </button>
                <button
                  type="button"
                  onClick={() => setShowPdfModal(true)}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-100 hover:bg-slate-200/80 text-slate-800 text-xs font-semibold transition"
                >
                  <BookOpen className="w-3.5 h-3.5" />
                  Mở bản PDF gốc
                </button>
                {data.document.url && (
                  <a
                    href={data.document.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-200 bg-white hover:border-blue-300 text-slate-600 hover:text-blue-700 text-xs font-semibold transition"
                  >
                    <ExternalLink className="w-3.5 h-3.5" />
                    Trang nguồn chính thống
                  </a>
                )}
              </div>
            </section>

            {/* Tóm tắt nhanh dễ hiểu (giúp người dân nắm nội dung cốt lõi trong 30 giây) */}
            <section className="grid lg:grid-cols-12 gap-5">
              <div className="lg:col-span-8 space-y-5">
                <div className="bg-white rounded-2xl border border-blue-200/80 p-5 shadow-sm space-y-4">
                  <h2 className="text-sm sm:text-base font-bold text-slate-900 flex items-center gap-2">
                    <Sparkles className="w-4 h-4 text-blue-600" />
                    Tóm tắt nhanh dễ hiểu
                  </h2>

                  <div className="space-y-3 text-sm text-slate-700 leading-relaxed">
                    <div className="p-3.5 rounded-xl bg-blue-50/60 border border-blue-100">
                      <div className="text-xs font-bold text-blue-800 uppercase tracking-wide mb-1">
                        Phạm vi điều chỉnh
                      </div>
                      <p className="text-[13.5px]">{data.overview.scope_summary}</p>
                    </div>

                    {data.overview.subject_summary && (
                      <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200/80">
                        <div className="text-xs font-bold text-slate-700 uppercase tracking-wide mb-1">
                          Đối tượng áp dụng
                        </div>
                        <p className="text-[13.5px]">{data.overview.subject_summary}</p>
                      </div>
                    )}

                    {data.overview.highlights.length > 0 && (
                      <div className="space-y-2 pt-1">
                        <div className="text-xs font-bold text-slate-600 uppercase tracking-wide">
                          Điểm nổi bật cần lưu ý
                        </div>
                        <div className="space-y-2">
                          {data.overview.highlights.map((h, i) => (
                            <div key={i} className="p-3 rounded-xl border border-slate-200/80 bg-white">
                              <div className="text-xs font-bold text-indigo-700">{h.dieu}</div>
                              <p className="text-xs text-slate-600 mt-1 leading-relaxed">{h.excerpt}</p>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                {/* Tra cứu nhanh từng Điều luật HOẶC nhúng trực tiếp bản PDF gốc khi văn bản là PDF scan */}
                <div className="bg-white rounded-2xl border border-slate-200/90 p-5 shadow-sm space-y-4">
                  {data.articles.length === 0 && data.overview.inline_pdf_url ? (
                    <>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <h2 className="text-sm sm:text-base font-bold text-slate-900">
                            Toàn văn Bản PDF gốc có dấu đỏ
                          </h2>
                          <p className="text-xs text-slate-500 mt-0.5">
                            Văn bản được phát hành dạng bản scan PDF — hiển thị trực tiếp từ bộ nhớ đệm hệ thống.
                          </p>
                        </div>
                        <a
                          href={data.overview.inline_pdf_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-blue-50 hover:bg-blue-100 text-blue-700 text-xs font-semibold transition"
                        >
                          <ExternalLink className="w-3.5 h-3.5" />
                          Mở PDF tab mới
                        </a>
                      </div>
                      <iframe
                        src={data.overview.inline_pdf_url}
                        title={data.document.ten}
                        className="w-full h-[760px] rounded-xl border border-slate-200 bg-slate-100"
                      />
                    </>
                  ) : (
                    <>
                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <h2 className="text-sm sm:text-base font-bold text-slate-900">
                          Nội dung chi tiết theo từng Điều ({filteredArticles.length})
                        </h2>
                        <div className="relative w-full sm:w-72">
                          <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                          <input
                            type="text"
                            value={searchArt}
                            onChange={(e) => setSearchArt(e.target.value)}
                            placeholder="Tìm nhanh Điều số hoặc từ khóa..."
                            className="w-full pl-8 pr-3 py-1.5 text-xs border border-slate-200 rounded-xl bg-slate-50 focus:bg-white focus:border-blue-500 focus:outline-none"
                          />
                        </div>
                      </div>

                      {filteredArticles.length === 0 ? (
                        <div className="p-8 text-center text-xs text-slate-400 border border-dashed border-slate-200 rounded-xl">
                          Không có Điều luật nào khớp với từ khóa tìm kiếm.
                        </div>
                      ) : (
                        <div className="space-y-2">
                          {visibleArticles.map((art) => {
                            const open = Boolean(expandedArticles[art.id])
                            return (
                              <div
                                key={art.id}
                                className="rounded-xl border border-slate-200/90 overflow-hidden bg-white"
                              >
                                <button
                                  type="button"
                                  onClick={() =>
                                    setExpandedArticles((prev) => ({ ...prev, [art.id]: !prev[art.id] }))
                                  }
                                  className="w-full px-4 py-3 text-left flex items-center justify-between gap-3 hover:bg-slate-50/90 transition"
                                >
                                  <div className="min-w-0">
                                    <span className="text-xs font-bold text-blue-700 mr-2">Điều {art.so_thu_tu}.</span>
                                    <span className="text-xs sm:text-[13px] font-semibold text-slate-800">
                                      {art.tieu_de || 'Nội dung quy định'}
                                    </span>
                                  </div>
                                  {open ? (
                                    <ChevronUp className="w-4 h-4 text-slate-400 shrink-0" />
                                  ) : (
                                    <ChevronDown className="w-4 h-4 text-slate-400 shrink-0" />
                                  )}
                                </button>
                                {open && (
                                  <div className="px-4 pb-4 pt-2 border-t border-slate-100 bg-slate-50/50 text-xs sm:text-[13.5px] text-slate-700 whitespace-pre-line leading-relaxed">
                                    {art.noi_dung}
                                  </div>
                                )}
                              </div>
                            )
                          })}

                          {!showAllArticles && filteredArticles.length > 12 && !searchArt && !selectedChapter && (
                            <button
                              type="button"
                              onClick={() => setShowAllArticles(true)}
                              className="w-full py-2.5 rounded-xl border border-slate-200 bg-slate-50 hover:bg-slate-100 text-xs font-semibold text-blue-700 transition"
                            >
                              Xem toàn bộ {filteredArticles.length} Điều luật
                            </button>
                          )}
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>

              {/* Cột phải: Mục lục Chương + Từ khóa + Văn bản cùng lĩnh vực */}
              <aside className="lg:col-span-4 space-y-4">
                {data.chapters.length > 0 && (
                  <div className="bg-white rounded-2xl border border-slate-200/90 p-4 shadow-sm space-y-2.5">
                    <div className="text-xs font-bold uppercase tracking-wide text-slate-500">
                      Mục lục Chương ({data.chapters.length})
                    </div>
                    <div className="space-y-1 max-h-72 overflow-y-auto pr-1">
                      <button
                        type="button"
                        onClick={() => setSelectedChapter('')}
                        className={`w-full text-left px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                          !selectedChapter ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100'
                        }`}
                      >
                        Tất cả các Chương
                      </button>
                      {data.chapters.map((ch, idx) => (
                        <button
                          key={idx}
                          type="button"
                          onClick={() => setSelectedChapter(ch.label)}
                          className={`w-full text-left px-3 py-1.5 rounded-lg text-xs font-medium transition line-clamp-2 ${
                            selectedChapter === ch.label
                              ? 'bg-blue-600 text-white'
                              : 'text-slate-700 hover:bg-slate-100'
                          }`}
                        >
                          {ch.label}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {data.overview.keywords.length > 0 && (
                  <div className="bg-white rounded-2xl border border-slate-200/90 p-4 shadow-sm space-y-2.5">
                    <div className="text-xs font-bold uppercase tracking-wide text-slate-500 flex items-center gap-1.5">
                      <Tag className="w-3.5 h-3.5" /> Chủ đề chính
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {data.overview.keywords.map((kw, i) => (
                        <span
                          key={i}
                          className="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-700 text-[11px] font-medium"
                        >
                          {kw}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {data.related.length > 0 && (
                  <div className="bg-white rounded-2xl border border-slate-200/90 p-4 shadow-sm space-y-2.5">
                    <div className="text-xs font-bold uppercase tracking-wide text-slate-500">
                      Văn bản cùng lĩnh vực
                    </div>
                    <div className="space-y-2">
                      {data.related.map((rd) => (
                        <Link
                          key={rd.id}
                          to={`/updates/${rd.id}`}
                          onMouseEnter={() => prefetchLegalUpdateDetail(rd.id)}
                          className="block p-2.5 rounded-xl border border-slate-200/80 hover:border-blue-300 hover:bg-blue-50/40 transition"
                        >
                          <div className="text-[11px] font-mono font-semibold text-blue-700">
                            {rd.so_hieu || rd.loai_van_ban}
                          </div>
                          <div className="text-xs font-semibold text-slate-800 line-clamp-2 mt-0.5">{rd.ten}</div>
                        </Link>
                      ))}
                    </div>
                  </div>
                )}
              </aside>
            </section>
          </>
        )}
      </main>

      <LegalFormModal open={showFormModal} onClose={() => setShowFormModal(false)} />
      {showPdfModal && data && (
        <LegalDocumentViewerModal
          documentId={data.document.id}
          articles={[]}
          onClose={() => setShowPdfModal(false)}
        />
      )}
    </div>
  )
}
