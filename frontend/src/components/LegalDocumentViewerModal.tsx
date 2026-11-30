import { useEffect, useMemo, useRef, useState } from 'react'
import {
  ChevronLeft,
  ChevronRight,
  Download,
  ExternalLink,
  FileCheck2,
  FileText,
  Highlighter,
  Info,
  Landmark,
  Loader2,
  X,
} from 'lucide-react'

interface DocBlock {
  block_id: string
  level: string
  so_thu_tu: string
  heading: string
  text: string
  is_highlighted: boolean
  is_primary: boolean
  matched_terms: string[]
}

interface DocPage {
  page_number: number
  blocks: DocBlock[]
}

interface HighlightItem {
  id: string
  page_number: number
  block_id?: string
  article_so: string
  heading: string
  excerpt: string
  is_primary: boolean
  matched_terms?: string[]
}

interface OfficialDocPayload {
  document: {
    id: number
    ten: string
    so_hieu?: string
    loai_van_ban?: string
    co_quan_ban_hanh?: string
    ngay_ban_hanh?: string
    ngay_hieu_luc?: string
    tinh_trang_hieu_luc?: string
    linh_vuc?: string
    url: string
    total_articles: number
  }
  total_pages: number
  match_terms: string[]
  highlights: HighlightItem[]
  pages: DocPage[]
}

interface OfficialPdfInfo {
  found: boolean
  source?: string
  official_pdf_url?: string
  chinhphu_page_url?: string
  total_pages?: number
  is_scanned?: boolean
  file_size?: number
  highlights?: HighlightItem[]
}

interface Props {
  documentId: number
  articles?: string[]
  query?: string
  initialArticle?: string
  onClose: () => void
}

function escapeRegExp(s: string) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function HighlightedText({ text, terms }: { text: string; terms: string[] }) {
  if (!text) return null
  const validTerms = terms.filter((t) => t && t.trim().length >= 2).sort((a, b) => b.length - a.length)
  if (validTerms.length === 0) return <>{text}</>

  const regex = new RegExp(`(${validTerms.map(escapeRegExp).join('|')})`, 'gi')
  const parts = text.split(regex)
  return (
    <>
      {parts.map((part, i) =>
        i % 2 === 1 ? (
          <mark
            key={i}
            className="bg-yellow-300 text-slate-950 px-0.5 rounded font-semibold shadow-[0_1px_0_rgba(234,179,8,0.6)]"
          >
            {part}
          </mark>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </>
  )
}

export default function LegalDocumentViewerModal({
  documentId,
  articles = [],
  query = '',
  initialArticle,
  onClose,
}: Props) {
  const [viewMode, setViewMode] = useState<'official_pdf' | 'vbpl_text'>('official_pdf')
  const [data, setData] = useState<OfficialDocPayload | null>(null)
  const [pdfInfo, setPdfInfo] = useState<OfficialPdfInfo | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadingPdf, setLoadingPdf] = useState(true)
  const [error, setError] = useState('')
  const [activeHighlightId, setActiveHighlightId] = useState<string | null>(null)
  const [currentPage, setCurrentPage] = useState(1)
  const [pdfPage, setPdfPage] = useState(1)

  const pageRefs = useRef<Record<number, HTMLDivElement | null>>({})
  const blockRefs = useRef<Record<string, HTMLDivElement | null>>({})

  const queryParamsStr = useMemo(() => {
    const params = new URLSearchParams()
    if (articles.length > 0) params.set('articles', articles.join(','))
    if (query) params.set('q', query)
    return params.toString()
  }, [articles.join(','), query])

  useEffect(() => {
    setLoading(true)
    setLoadingPdf(true)
    setError('')

    // 1. Tải toàn văn gốc từ vbpl.vn (có highlight chính xác từng từ)
    fetch(`/api/chat/document/${documentId}/pages?${queryParamsStr}`)
      .then((r) => {
        if (!r.ok) throw new Error('Không thể tải nội dung văn bản.')
        return r.json()
      })
      .then((payload: OfficialDocPayload) => {
        setData(payload)
        if (payload.highlights.length > 0) {
          const target =
            (initialArticle &&
              payload.highlights.find(
                (h) => (h.article_so || '').toLowerCase() === initialArticle.toLowerCase(),
              )) ||
            payload.highlights[0]
          setActiveHighlightId(target.id)
          setCurrentPage(target.page_number)
        }
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))

    // 2. Tải file PDF chính gốc có dấu đỏ từ vanban.chinhphu.vn
    fetch(`/api/chat/document/${documentId}/official-pdf-info?${queryParamsStr}`)
      .then((r) => (r.ok ? r.json() : { found: false }))
      .then((info: OfficialPdfInfo) => {
        setPdfInfo(info)
        if (info.found) {
          setViewMode('official_pdf')
          const firstHit =
            (initialArticle &&
              info.highlights?.find(
                (h) => (h.article_so || '').toLowerCase() === initialArticle.toLowerCase(),
              )) ||
            info.highlights?.[0]
          setPdfPage(firstHit?.page_number || 1)
        } else {
          setViewMode('vbpl_text')
        }
      })
      .catch(() => {
        setPdfInfo({ found: false })
        setViewMode('vbpl_text')
      })
      .finally(() => setLoadingPdf(false))
  }, [documentId, queryParamsStr, initialArticle])

  // Cuộn tới đoạn highlight khi chuyển sang tab toàn văn vbpl.vn
  useEffect(() => {
    if (viewMode === 'vbpl_text' && data && activeHighlightId) {
      const target = data.highlights.find((h) => h.id === activeHighlightId)
      if (target?.block_id) {
        setTimeout(() => {
          blockRefs.current[target.block_id!]?.scrollIntoView({ behavior: 'smooth', block: 'center' })
        }, 120)
      }
    }
  }, [viewMode, data, activeHighlightId])

  const highlightedPages = useMemo(() => {
    if (!data) return []
    const map = new Map<number, number>()
    for (const h of data.highlights) {
      map.set(h.page_number, (map.get(h.page_number) || 0) + 1)
    }
    return Array.from(map.entries()).sort((a, b) => a[0] - b[0])
  }, [data])

  const pdfHighlightedPages = useMemo(() => {
    if (!pdfInfo?.highlights) return []
    const map = new Map<number, number>()
    for (const h of pdfInfo.highlights) {
      map.set(h.page_number, (map.get(h.page_number) || 0) + 1)
    }
    return Array.from(map.entries()).sort((a, b) => a[0] - b[0])
  }, [pdfInfo])

  const jumpToHighlight = (h: HighlightItem) => {
    setActiveHighlightId(h.id)
    setCurrentPage(h.page_number)
    const el = (h.block_id ? blockRefs.current[h.block_id] : null) || pageRefs.current[h.page_number]
    el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }

  const jumpToPage = (pageNum: number) => {
    setCurrentPage(pageNum)
    pageRefs.current[pageNum]?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  const totalPdfPages = pdfInfo?.total_pages || 1
  const pdfDownloadHref = `/api/chat/document/${documentId}/pdf?${queryParamsStr}`

  return (
    <div className="fixed inset-0 bg-slate-950/75 backdrop-blur-sm z-50 flex items-center justify-center p-2 sm:p-4">
      <div className="bg-slate-100 rounded-2xl w-full max-w-7xl h-[93vh] shadow-2xl border border-slate-300 flex flex-col overflow-hidden">
        {/* Top Toolbar */}
        <div className="bg-slate-900 text-white px-5 py-3 flex flex-wrap items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-9 h-9 rounded-lg bg-red-700/90 border border-amber-400/50 flex items-center justify-center shrink-0">
              <Landmark className="w-5 h-5 text-amber-300" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-amber-400/20 text-amber-300 border border-amber-400/30">
                  Văn bản chính thức — {data?.document.co_quan_ban_hanh || 'Quốc hội'}
                </span>
                {data?.document.so_hieu && (
                  <span className="text-xs text-slate-300 font-mono">Số: {data.document.so_hieu}</span>
                )}
              </div>
              <h3 className="font-bold text-sm sm:text-base truncate mt-0.5">
                {data?.document.ten || 'Đang tải văn bản pháp luật...'}
              </h3>
            </div>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            {/* Mode Switcher */}
            <div className="flex bg-slate-800 p-1 rounded-lg border border-slate-700 text-xs">
              <button
                onClick={() => setViewMode('official_pdf')}
                disabled={!loadingPdf && !pdfInfo?.found}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md font-semibold transition ${
                  viewMode === 'official_pdf'
                    ? 'bg-red-600 text-white shadow'
                    : 'text-slate-300 hover:text-white disabled:opacity-40'
                }`}
              >
                <FileCheck2 className="w-3.5 h-3.5" />
                PDF chính gốc (dấu đỏ)
              </button>
              <button
                onClick={() => setViewMode('vbpl_text')}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md font-semibold transition ${
                  viewMode === 'vbpl_text'
                    ? 'bg-amber-500 text-slate-950 shadow'
                    : 'text-slate-300 hover:text-white'
                }`}
              >
                <Highlighter className="w-3.5 h-3.5" />
                Toàn văn vbpl.vn (Highlight)
              </button>
            </div>

            <a
              href={pdfInfo?.official_pdf_url || pdfDownloadHref}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-500 hover:bg-emerald-600 text-slate-950 font-semibold text-xs transition"
            >
              <Download className="w-3.5 h-3.5" />
              {pdfInfo?.found ? 'Tải PDF gốc (.signed.pdf)' : 'Tải PDF'}
            </a>

            {data?.document.url && (
              <a
                href={data.document.url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs transition"
              >
                <ExternalLink className="w-3.5 h-3.5" />
                vbpl.vn
              </a>
            )}

            <button
              onClick={onClose}
              className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-300 hover:text-white"
              title="Đóng"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Body */}
        {loading && loadingPdf ? (
          <div className="flex-1 flex flex-col items-center justify-center text-slate-500 gap-2">
            <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
            <span className="text-sm">Đang tải file PDF chính gốc của Quốc hội từ Cổng TTĐT Chính phủ...</span>
          </div>
        ) : error && !pdfInfo?.found ? (
          <div className="flex-1 flex items-center justify-center text-red-600 p-6 text-sm">{error}</div>
        ) : viewMode === 'official_pdf' && pdfInfo?.found ? (
          /* ===================== TAB 1: REAL OFFICIAL SIGNED PDF ===================== */
          <div className="flex-1 flex flex-col md:flex-row overflow-hidden">
            {/* Left Sidebar: Highlight / Page list on Official PDF */}
            <aside className="w-full md:w-80 lg:w-96 bg-white border-b md:border-b-0 md:border-r border-slate-200 flex flex-col shrink-0 max-h-60 md:max-h-none">
              <div className="p-3.5 border-b border-slate-200 bg-red-50/70">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-1.5 text-xs font-bold text-red-900 uppercase">
                    <FileCheck2 className="w-4 h-4 text-red-700" />
                    Bản PDF chính gốc Quốc hội
                  </div>
                  <span className="text-[11px] font-bold text-red-800 bg-red-100 px-2 py-0.5 rounded-full">
                    {totalPdfPages} trang
                  </span>
                </div>
                <div className="mt-1.5 text-[11px] text-slate-600">
                  Nguồn chính thức:{' '}
                  <a
                    href={pdfInfo.official_pdf_url}
                    target="_blank"
                    rel="noreferrer"
                    className="text-blue-600 hover:underline font-medium break-all"
                  >
                    datafiles.chinhphu.vn
                  </a>
                </div>

                {pdfInfo.is_scanned && (
                  <div className="mt-2 p-2 rounded-lg bg-emerald-50 border border-emerald-200 text-[11px] text-emerald-900 flex items-start gap-1.5">
                    <Info className="w-3.5 h-3.5 shrink-0 mt-0.5 text-emerald-600" />
                    <span>
                      Đã định vị chính xác Điều luật trên <strong>bản scan dấu đỏ</strong> bằng OCR và vẽ khung highlight trực tiếp lên trang PDF gốc.
                    </span>
                  </div>
                )}

                {/* Quick Page Jump Pills */}
                {pdfHighlightedPages.length > 0 && (
                  <div className="mt-2.5 flex flex-wrap gap-1.5">
                    {pdfHighlightedPages.map(([pno]) => (
                      <button
                        key={pno}
                        onClick={() => setPdfPage(pno)}
                        className={`px-2.5 py-1 rounded-md text-xs font-semibold border transition ${
                          pdfPage === pno
                            ? 'bg-red-600 text-white border-red-700'
                            : 'bg-white text-red-800 border-red-200 hover:bg-red-50'
                        }`}
                      >
                        Trang {pno}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {/* Highlight Items List */}
              <div className="flex-1 overflow-y-auto divide-y divide-slate-100">
                {(pdfInfo.highlights || []).map((h) => (
                  <button
                    key={h.id}
                    onClick={() => setPdfPage(h.page_number)}
                    className={`w-full text-left p-3.5 hover:bg-amber-50/70 transition ${
                      pdfPage === h.page_number
                        ? 'bg-amber-50 border-l-4 border-red-600'
                        : 'border-l-4 border-transparent'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 mb-1">
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-red-100 text-red-800 text-[11px] font-bold">
                        <FileText className="w-3 h-3" /> Trang {h.page_number} / {totalPdfPages}
                      </span>
                      <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-200 text-amber-950">
                        Điều {h.article_so}
                      </span>
                    </div>
                    <div className="font-semibold text-xs text-slate-900">{h.heading}</div>
                    <p className="text-[11px] text-slate-600 mt-1 line-clamp-2">{h.excerpt}</p>
                  </button>
                ))}

                {/* All Pages Quick Grid */}
                <div className="p-3.5">
                  <div className="text-[11px] font-bold uppercase text-slate-500 mb-2">
                    Chuyển nhanh trang PDF gốc:
                  </div>
                  <div className="grid grid-cols-6 gap-1.5">
                    {Array.from({ length: totalPdfPages }, (_, i) => i + 1).map((pno) => {
                      const isHit = pdfHighlightedPages.some(([p]) => p === pno)
                      return (
                        <button
                          key={pno}
                          onClick={() => setPdfPage(pno)}
                          className={`py-1 rounded text-xs font-semibold border transition ${
                            pdfPage === pno
                              ? 'bg-slate-900 text-white border-slate-900'
                              : isHit
                              ? 'bg-amber-200 text-amber-950 border-amber-400'
                              : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-100'
                          }`}
                        >
                          {pno}
                        </button>
                      )
                    })}
                  </div>
                </div>
              </div>
            </aside>

            {/* Right Main Canvas: Real Official PDF Page Rendered */}
            <div className="flex-1 flex flex-col bg-slate-800 overflow-hidden">
              <div className="bg-slate-900/90 border-b border-slate-700 px-4 py-2 flex items-center justify-between text-xs text-slate-200 shrink-0">
                <span>
                  Đang xem <strong>bản gốc PDF Quốc hội</strong> — Trang{' '}
                  <strong className="text-amber-300">{pdfPage}</strong> / {totalPdfPages}
                </span>
                <div className="flex items-center gap-2">
                  <button
                    disabled={pdfPage <= 1}
                    onClick={() => setPdfPage((p) => Math.max(1, p - 1))}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 disabled:opacity-40"
                  >
                    <ChevronLeft className="w-4 h-4" /> Trang trước
                  </button>
                  <button
                    disabled={pdfPage >= totalPdfPages}
                    onClick={() => setPdfPage((p) => Math.min(totalPdfPages, p + 1))}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 disabled:opacity-40"
                  >
                    Trang sau <ChevronRight className="w-4 h-4" />
                  </button>
                </div>
              </div>

              <div className="flex-1 overflow-auto p-4 sm:p-6 flex justify-center items-start">
                <img
                  key={`${documentId}_${pdfPage}_${queryParamsStr}`}
                  src={`/api/chat/document/${documentId}/official-pdf-page/${pdfPage}?${queryParamsStr}`}
                  alt={`Trang ${pdfPage} bản PDF chính gốc`}
                  className="max-w-full w-[780px] bg-white shadow-2xl rounded-sm border border-slate-600"
                />
              </div>
            </div>
          </div>
        ) : (
          /* ===================== TAB 2: OFFICIAL VBPL.VN FULL TEXT WITH EXACT HIGHLIGHTS ===================== */
          data && (
            <div className="flex-1 flex flex-col md:flex-row overflow-hidden">
              <aside className="w-full md:w-80 lg:w-96 bg-white border-b md:border-b-0 md:border-r border-slate-200 flex flex-col shrink-0 max-h-60 md:max-h-none">
                <div className="p-3.5 border-b border-slate-200 bg-amber-50/70">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-1.5 text-xs font-bold text-amber-900 uppercase tracking-wide">
                      <Highlighter className="w-4 h-4 text-amber-600" />
                      Vị trí được Highlight ({data.highlights.length})
                    </div>
                    <span className="text-[11px] font-semibold text-amber-800 bg-amber-200/70 px-2 py-0.5 rounded-full">
                      {highlightedPages.length} / {data.total_pages} trang
                    </span>
                  </div>

                  {highlightedPages.length > 0 && (
                    <div className="mt-2.5 flex flex-wrap gap-1.5">
                      {highlightedPages.map(([pno, count]) => (
                        <button
                          key={pno}
                          onClick={() => jumpToPage(pno)}
                          className={`px-2.5 py-1 rounded-md text-xs font-semibold transition border ${
                            currentPage === pno
                              ? 'bg-amber-500 text-white border-amber-600 shadow-sm'
                              : 'bg-white text-amber-900 border-amber-300 hover:bg-amber-100'
                          }`}
                        >
                          Trang {pno} ({count})
                        </button>
                      ))}
                    </div>
                  )}
                </div>

                <div className="flex-1 overflow-y-auto divide-y divide-slate-100">
                  {data.highlights.map((h, idx) => {
                    const isActive = activeHighlightId === h.id
                    return (
                      <button
                        key={h.id}
                        onClick={() => jumpToHighlight(h)}
                        className={`w-full text-left p-3.5 transition hover:bg-amber-50/70 ${
                          isActive
                            ? 'bg-amber-50 border-l-4 border-amber-500'
                            : 'border-l-4 border-transparent'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2 mb-1">
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-blue-100 text-blue-800 text-[11px] font-bold">
                            <FileText className="w-3 h-3" /> Trang {h.page_number}
                          </span>
                          {h.is_primary ? (
                            <span className="px-2 py-0.5 rounded-full bg-amber-200 text-amber-950 text-[10px] font-bold">
                              Trích dẫn chính #{idx + 1}
                            </span>
                          ) : (
                            <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 text-[10px] font-medium">
                              Nội dung liên quan
                            </span>
                          )}
                        </div>
                        <div className="font-semibold text-xs text-slate-900 line-clamp-1">
                          {h.heading || `Điều ${h.article_so}`}
                        </div>
                        <p className="text-[11px] text-slate-600 mt-1 line-clamp-2 leading-relaxed">
                          <HighlightedText text={h.excerpt} terms={data.match_terms} />
                        </p>
                      </button>
                    )
                  })}
                </div>
              </aside>

              <div className="flex-1 overflow-y-auto p-4 sm:p-8 space-y-8 bg-slate-200/80">
                {data.pages.map((page) => (
                  <div
                    key={page.page_number}
                    ref={(el) => {
                      pageRefs.current[page.page_number] = el
                    }}
                    className="max-w-[790px] mx-auto bg-white shadow-lg border border-slate-300 rounded-sm px-6 sm:px-12 py-8 sm:py-11 relative"
                    style={{ fontFamily: "'Times New Roman', Georgia, serif" }}
                  >
                    <div className="absolute top-3 right-4 text-[11px] font-sans font-semibold text-slate-400">
                      Trang {page.page_number} / {data.total_pages}
                    </div>

                    {page.page_number === 1 && (
                      <div className="mb-8 pb-5 border-b border-slate-200">
                        <div className="grid grid-cols-2 gap-4 text-center text-xs sm:text-sm">
                          <div>
                            <div className="font-bold uppercase tracking-wide text-slate-900">
                              {data.document.co_quan_ban_hanh || 'QUỐC HỘI'}
                            </div>
                            <div className="w-24 h-[1px] bg-slate-800 mx-auto my-1.5" />
                            <div className="text-slate-700">Số: {data.document.so_hieu || '—'}</div>
                          </div>
                          <div>
                            <div className="font-bold uppercase text-slate-900">
                              CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM
                            </div>
                            <div className="font-bold text-slate-800 mt-0.5">Độc lập - Tự do - Hạnh phúc</div>
                            <div className="w-36 h-[1px] bg-slate-800 mx-auto my-1.5" />
                            {data.document.ngay_ban_hanh && (
                              <div className="italic text-slate-600 text-xs">
                                Ban hành ngày {data.document.ngay_ban_hanh}
                              </div>
                            )}
                          </div>
                        </div>
                        <div className="mt-6 text-center">
                          <h2 className="text-lg sm:text-xl font-bold uppercase text-slate-950">
                            {data.document.ten}
                          </h2>
                          <div className="mt-1.5 text-xs font-sans text-slate-500">
                            Toàn văn chính thức từ CSDL Quốc gia vbpl.vn • {data.document.total_articles} Điều
                          </div>
                        </div>
                      </div>
                    )}

                    <div className="space-y-3.5 text-[15px] leading-7 text-slate-900">
                      {page.blocks.map((blk) => {
                        const isSelected =
                          activeHighlightId &&
                          data.highlights.some(
                            (h) => h.id === activeHighlightId && h.block_id === blk.block_id,
                          )

                        if (blk.level === 'phan' || blk.level === 'chuong' || blk.level === 'muc') {
                          return (
                            <div
                              key={blk.block_id}
                              className="text-center font-bold uppercase text-slate-950 pt-3 pb-1 text-base"
                            >
                              {blk.heading}
                            </div>
                          )
                        }

                        return (
                          <div
                            key={blk.block_id}
                            ref={(el) => {
                              blockRefs.current[blk.block_id] = el
                            }}
                            className={`rounded-lg px-3.5 py-2.5 transition-all duration-300 ${
                              blk.is_primary
                                ? 'bg-amber-100/95 border-l-4 border-amber-500 shadow-sm'
                                : blk.is_highlighted
                                ? 'bg-yellow-50 border-l-4 border-yellow-400'
                                : ''
                            } ${isSelected ? 'ring-2 ring-amber-500 ring-offset-2' : ''}`}
                          >
                            {blk.heading && (
                              <div className="font-bold text-slate-950 flex items-center justify-between gap-2">
                                <span>
                                  <HighlightedText
                                    text={blk.heading}
                                    terms={blk.is_highlighted ? data.match_terms : []}
                                  />
                                </span>
                                {blk.is_primary && (
                                  <span className="font-sans text-[10px] font-bold uppercase px-2 py-0.5 rounded bg-amber-500 text-white shrink-0">
                                    Trích dẫn
                                  </span>
                                )}
                              </div>
                            )}
                            {blk.text && (
                              <div className="whitespace-pre-wrap mt-1 text-justify">
                                <HighlightedText
                                  text={blk.text}
                                  terms={blk.is_highlighted ? data.match_terms : []}
                                />
                              </div>
                            )}
                          </div>
                        )
                      })}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )
        )}
      </div>
    </div>
  )
}
