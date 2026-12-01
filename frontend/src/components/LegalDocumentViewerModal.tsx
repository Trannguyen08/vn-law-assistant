import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Download,
  ExternalLink,
  FileText,
  Highlighter,
  Landmark,
  Loader2,
  X,
} from 'lucide-react'

interface HighlightItem {
  id: string
  page_number: number
  article_so: string
  heading: string
  excerpt: string
  is_primary: boolean
}

interface DocMeta {
  id: number
  ten: string
  so_hieu?: string
  loai_van_ban?: string
  co_quan_ban_hanh?: string
  url?: string
}

interface OfficialPdfInfo {
  found: boolean
  document?: DocMeta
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

function getSourceHost(url?: string): string {
  if (!url) return 'Nguồn gốc'
  try {
    return new URL(url).hostname.replace(/^www\./, '') || 'Nguồn gốc'
  } catch {
    return 'Nguồn gốc'
  }
}

/**
 * Trang PDF lazy-load khi cuộn vào vùng nhìn thấy (IntersectionObserver),
 * giúp cuộn dọc liên tục mượt mà cho cả file PDF 80-150 trang.
 */
function LazyPdfPage({
  pageNumber,
  totalPages,
  documentId,
  queryParamsStr,
  isHighlightedPage,
  forceLoad,
  onBecomeVisible,
  registerRef,
}: {
  pageNumber: number
  totalPages: number
  documentId: number
  queryParamsStr: string
  isHighlightedPage: boolean
  forceLoad: boolean
  onBecomeVisible: (pno: number) => void
  registerRef: (pno: number, el: HTMLDivElement | null) => void
}) {
  const containerRef = useRef<HTMLDivElement | null>(null)
  const [shouldLoad, setShouldLoad] = useState(forceLoad)
  const [loaded, setLoaded] = useState(false)

  useEffect(() => {
    if (forceLoad) setShouldLoad(true)
  }, [forceLoad])

  useEffect(() => {
    const el = containerRef.current
    if (!el) return

    const loadObserver = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) {
          setShouldLoad(true)
        }
      },
      { rootMargin: '900px 0px' },
    )
    loadObserver.observe(el)

    const activeObserver = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) {
          onBecomeVisible(pageNumber)
        }
      },
      { threshold: 0.45 },
    )
    activeObserver.observe(el)

    return () => {
      loadObserver.disconnect()
      activeObserver.disconnect()
    }
  }, [pageNumber, onBecomeVisible])

  const imgSrc = `/api/chat/document/${documentId}/official-pdf-page/${pageNumber}?${queryParamsStr}`

  return (
    <div
      ref={(el) => {
        containerRef.current = el
        registerRef(pageNumber, el)
      }}
      className={`mx-auto w-full max-w-[860px] bg-white rounded-lg shadow-md border overflow-hidden transition ${
        isHighlightedPage ? 'border-amber-400 ring-2 ring-amber-300/60' : 'border-slate-300'
      }`}
    >
      {/* Nhãn số trang gọn phía trên tờ PDF */}
      <div
        className={`px-4 py-1.5 text-xs font-semibold flex items-center justify-between border-b ${
          isHighlightedPage
            ? 'bg-amber-50 text-slate-900 border-amber-200'
            : 'bg-slate-50 text-slate-600 border-slate-200'
        }`}
      >
        <span>
          Trang {pageNumber} / {totalPages}
        </span>
        {isHighlightedPage && (
          <span className="inline-flex items-center gap-1 text-[11px] font-bold text-red-700">
            <Highlighter className="w-3.5 h-3.5 text-amber-500" />
            Có đoạn trích dẫn
          </span>
        )}
      </div>

      {/* Nội dung ảnh trang PDF chính gốc */}
      <div className="relative bg-white min-h-[560px] sm:min-h-[960px] flex items-center justify-center">
        {shouldLoad ? (
          <>
            {!loaded && (
              <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-slate-500 bg-white">
                <Loader2 className="w-6 h-6 animate-spin text-blue-700" />
                <span className="text-xs">Đang hiển thị trang {pageNumber}...</span>
              </div>
            )}
            <img
              src={imgSrc}
              alt={`Trang ${pageNumber}`}
              onLoad={() => setLoaded(true)}
              className={`w-full h-auto block transition-opacity duration-200 ${loaded ? 'opacity-100' : 'opacity-0'}`}
            />
          </>
        ) : (
          <div className="text-xs text-slate-400">Trang {pageNumber}</div>
        )}
      </div>
    </div>
  )
}

export default function LegalDocumentViewerModal({
  documentId,
  articles = [],
  query = '',
  initialArticle,
  onClose,
}: Props) {
  const [docMeta, setDocMeta] = useState<DocMeta | null>(null)
  const [pdfInfo, setPdfInfo] = useState<OfficialPdfInfo | null>(null)
  const [loading, setLoading] = useState(true)
  const [activeHighlightId, setActiveHighlightId] = useState<string | null>(null)
  const [visiblePage, setVisiblePage] = useState(1)
  const [initialJumpDone, setInitialJumpDone] = useState(false)

  const pageRefs = useRef<Record<number, HTMLDivElement | null>>({})

  // Chỉ truyền danh sách Điều trích dẫn (không truyền query để tránh highlight từ khóa rải rác)
  const queryParamsStr = useMemo(() => {
    const params = new URLSearchParams()
    if (articles.length > 0) params.set('articles', articles.join(','))
    return params.toString()
  }, [articles.join(',')])

  useEffect(() => {
    setLoading(true)
    setInitialJumpDone(false)

    // Chỉ gọi 1 API duy nhất: trả luôn metadata văn bản + danh sách trang highlight trên PDF chính gốc
    fetch(`/api/chat/document/${documentId}/official-pdf-info?${queryParamsStr}`)
      .then((r) => (r.ok ? r.json() : { found: false }))
      .then((info: OfficialPdfInfo) => {
        if (info.document) setDocMeta(info.document)
        setPdfInfo(info)
        const hits = info.highlights || []
        if (hits.length > 0) {
          const target =
            (initialArticle &&
              hits.find((h) => (h.article_so || '').toLowerCase() === initialArticle.toLowerCase())) ||
            hits[0]
          setActiveHighlightId(target.id)
          setVisiblePage(target.page_number)
        } else {
          setVisiblePage(1)
        }
      })
      .catch(() => setPdfInfo({ found: false }))
      .finally(() => setLoading(false))
  }, [documentId, queryParamsStr, initialArticle])

  // Tự động cuộn thẳng tới trang chứa Điều trích dẫn đầu tiên sau khi mount danh sách trang
  useEffect(() => {
    if (!loading && pdfInfo?.found && !initialJumpDone) {
      const hits = pdfInfo.highlights || []
      const targetPage =
        (activeHighlightId && hits.find((h) => h.id === activeHighlightId)?.page_number) ||
        hits[0]?.page_number ||
        1
      if (targetPage > 1) {
        setTimeout(() => {
          pageRefs.current[targetPage]?.scrollIntoView({ behavior: 'auto', block: 'start' })
        }, 80)
      }
      setInitialJumpDone(true)
    }
  }, [loading, pdfInfo, activeHighlightId, initialJumpDone])

  // Đóng modal bằng phím Escape
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const highlights = pdfInfo?.highlights || []
  const highlightedPageSet = useMemo(() => new Set(highlights.map((h) => h.page_number)), [highlights])
  const totalPages = pdfInfo?.total_pages || 0
  const pageNumbers = useMemo(
    () => Array.from({ length: totalPages }, (_, i) => i + 1),
    [totalPages],
  )

  const scrollToPage = (pageNum: number, highlightId?: string) => {
    if (highlightId) setActiveHighlightId(highlightId)
    setVisiblePage(pageNum)
    pageRefs.current[pageNum]?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  const pdfDownloadHref = `/api/chat/document/${documentId}/pdf?${queryParamsStr}`
  const sourceUrl = pdfInfo?.official_pdf_url || pdfInfo?.chinhphu_page_url || docMeta?.url

  return (
    <div className="fixed inset-0 bg-slate-900/75 backdrop-blur-sm z-50 flex items-center justify-center p-2 sm:p-4">
      <div className="bg-white rounded-2xl w-full max-w-[1320px] h-[94vh] shadow-2xl border border-slate-300 flex flex-col overflow-hidden">
        {/* Top Toolbar — Bảng màu thống nhất: Đen, Đỏ, Xanh, Trắng, Vàng */}
        <div className="bg-slate-900 text-white px-5 py-3.5 flex flex-wrap items-center justify-between gap-3 shrink-0 border-b border-slate-800">
          <div className="flex items-center gap-3 min-w-0 flex-1">
            <div className="w-9 h-9 rounded-lg bg-red-700 flex items-center justify-center shrink-0">
              <Landmark className="w-5 h-5 text-amber-300" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-[11px] font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-red-700 text-white">
                  Bản PDF chính gốc
                </span>
                {docMeta?.so_hieu && (
                  <span className="text-xs text-amber-300 font-mono font-semibold">{docMeta.so_hieu}</span>
                )}
                {totalPages > 0 && (
                  <span className="text-xs text-slate-300 font-medium">
                    • Trang {visiblePage} / {totalPages}
                  </span>
                )}
              </div>
              <h3 className="font-bold text-sm sm:text-base text-white truncate mt-0.5">
                {docMeta?.ten || 'Đang tải văn bản pháp luật...'}
              </h3>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <a
              href={pdfDownloadHref}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-blue-700 hover:bg-blue-800 text-white text-xs font-semibold transition"
            >
              <Download className="w-4 h-4" />
              Tải PDF
            </a>
            {sourceUrl && (
              <a
                href={sourceUrl}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white/10 hover:bg-white/20 text-white text-xs font-medium transition"
              >
                {getSourceHost(sourceUrl)}
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
            )}
            <button
              onClick={onClose}
              title="Đóng (Esc)"
              className="p-2 rounded-lg text-slate-300 hover:text-white hover:bg-white/10 transition"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Body: Sidebar trích dẫn gọn bên trái + PDF cuộn dọc liên tục bên phải */}
        <div className="flex-1 flex min-h-0 overflow-hidden bg-slate-100">
          {/* Left Sidebar — Chỉ hiển thị các đoạn Điều luật được trích dẫn cho câu hỏi */}
          <aside className="hidden md:flex w-80 shrink-0 bg-white border-r border-slate-200 flex-col">
            <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wide text-slate-900">
                <Highlighter className="w-4 h-4 text-amber-500" />
                Đoạn trích dẫn ({highlights.length})
              </div>
              {highlights.length > 0 && (
                <span className="text-[11px] font-semibold text-blue-700">Bấm để nhảy tới trang</span>
              )}
            </div>

            <div className="flex-1 overflow-y-auto p-3 space-y-2.5">
              {loading ? (
                <div className="py-10 flex flex-col items-center justify-center gap-2 text-slate-500">
                  <Loader2 className="w-5 h-5 animate-spin text-blue-700" />
                  <span className="text-xs">Đang định vị đoạn trích dẫn...</span>
                </div>
              ) : highlights.length === 0 ? (
                <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-600 leading-relaxed">
                  Văn bản này được mở ở chế độ xem toàn bộ file PDF chính gốc. Bạn có thể cuộn dọc trực tiếp ở khung bên phải để đọc từng trang.
                </div>
              ) : (
                highlights.map((h) => {
                  const isActive = h.id === activeHighlightId
                  return (
                    <button
                      key={h.id}
                      type="button"
                      onClick={() => scrollToPage(h.page_number, h.id)}
                      className={`w-full text-left p-3.5 rounded-xl border transition ${
                        isActive
                          ? 'bg-amber-50 border-amber-400 border-l-4 border-l-red-700 shadow-sm'
                          : 'bg-white border-slate-200 hover:border-blue-400 hover:bg-slate-50'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2 mb-1.5">
                        <span className="inline-flex items-center gap-1 text-[11px] font-bold px-2 py-0.5 rounded bg-red-50 text-red-700 border border-red-200">
                          <FileText className="w-3 h-3" />
                          Trang {h.page_number}
                        </span>
                        <span className="text-[11px] font-bold px-2 py-0.5 rounded bg-amber-200 text-slate-900">
                          Điều {h.article_so}
                        </span>
                      </div>
                      <div className="font-bold text-[13.5px] text-slate-900 leading-snug">
                        {h.heading}
                      </div>
                      {h.excerpt && (
                        <p className="text-xs text-slate-600 mt-1.5 line-clamp-3 leading-relaxed">
                          {h.excerpt}
                        </p>
                      )}
                    </button>
                  )
                })
              )}
            </div>
          </aside>

          {/* Right Pane — Continuous Vertical PDF Scroll Viewer */}
          <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-5">
            {loading ? (
              <div className="h-full flex flex-col items-center justify-center gap-3 text-slate-600">
                <Loader2 className="w-8 h-8 animate-spin text-blue-700" />
                <p className="text-sm font-medium">Đang tải file PDF chính gốc & đánh dấu đoạn trích dẫn...</p>
              </div>
            ) : !pdfInfo?.found || totalPages === 0 ? (
              <div className="max-w-lg mx-auto my-auto bg-white rounded-2xl border border-slate-200 p-8 text-center shadow-sm">
                <FileText className="w-10 h-10 text-red-700 mx-auto mb-3" />
                <h4 className="text-base font-bold text-slate-900">
                  Chưa có file PDF chính gốc lưu cục bộ cho văn bản này
                </h4>
                <p className="text-sm text-slate-600 mt-1.5 leading-relaxed">
                  Bạn có thể tải bản PDF xuất chuẩn từ hệ thống hoặc mở trực tiếp trên cổng thông tin nguồn gốc.
                </p>
                <div className="mt-5 flex items-center justify-center gap-3">
                  <a
                    href={pdfDownloadHref}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-700 hover:bg-blue-800 text-white text-sm font-semibold transition"
                  >
                    <Download className="w-4 h-4" />
                    Tải bản PDF
                  </a>
                  {sourceUrl && (
                    <a
                      href={sourceUrl}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-sm font-semibold transition"
                    >
                      Mở nguồn gốc
                      <ExternalLink className="w-4 h-4" />
                    </a>
                  )}
                </div>
              </div>
            ) : (
              pageNumbers.map((pno) => (
                <LazyPdfPage
                  key={pno}
                  pageNumber={pno}
                  totalPages={totalPages}
                  documentId={documentId}
                  queryParamsStr={queryParamsStr}
                  isHighlightedPage={highlightedPageSet.has(pno)}
                  forceLoad={Math.abs(pno - visiblePage) <= 2 || highlightedPageSet.has(pno)}
                  onBecomeVisible={setVisiblePage}
                  registerRef={(num, el) => {
                    pageRefs.current[num] = el
                  }}
                />
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
