import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  Download,
  ExternalLink,
  FileText,
  Highlighter,
  Landmark,
  Loader2,
  Search,
  X,
} from 'lucide-react'

const PDF_INFO_CACHE = new Map<string, Promise<OfficialPdfInfo>>()
const PDF_INFO_SYNC_CACHE = new Map<string, OfficialPdfInfo>()

function _buildPdfCacheKey(documentId: number, articles: string[] = []): { key: string; qs: string } {
  const params = new URLSearchParams()
  const cleanArts = Array.from(new Set(articles.map((a) => a.trim()).filter(Boolean)))
  if (cleanArts.length > 0) params.set('articles', cleanArts.join(','))
  const qs = params.toString()
  return { key: `${documentId}:${qs}`, qs }
}

export function getCachedOfficialPdfInfoSync(
  documentId: number,
  articles: string[] = [],
): OfficialPdfInfo | null {
  const { key } = _buildPdfCacheKey(documentId, articles)
  return PDF_INFO_SYNC_CACHE.get(key) || null
}

export function prefetchOfficialPdfInfo(documentId: number, articles: string[] = []): Promise<OfficialPdfInfo> {
  const { key, qs } = _buildPdfCacheKey(documentId, articles)
  const existing = PDF_INFO_CACHE.get(key)
  if (existing) return existing

  const req = fetch(`/api/chat/document/${documentId}/official-pdf-info?${qs}`)
    .then((r) => (r.ok ? r.json() : { found: false }))
    .then((info: OfficialPdfInfo) => {
      if (info?.found) {
        if (!info.has_estimated) {
          PDF_INFO_SYNC_CACHE.set(key, info)
        } else {
          // Nếu đang là vị trí ước lượng trên PDF scan -> xóa khỏi promise cache sau 2s để lần sau lấy tọa độ OCR chính xác!
          setTimeout(() => PDF_INFO_CACHE.delete(key), 2000)
        }
        // Tải sẵn ảnh PNG của 2 trang đầu chứa đoạn highlight vào cache trình duyệt (đúng pdf_variant!)
        const variantParam = info.pdf_variant ? `&variant=${info.pdf_variant}` : ''
        const seen = new Set<number>()
        for (const h of (info.highlights || []).slice(0, 2)) {
          const pno = h?.page_number
          if (pno && !seen.has(pno)) {
            seen.add(pno)
            const preImg = new Image()
            preImg.src = `/api/chat/document/${documentId}/official-pdf-page/${pno}?${qs}${variantParam}`
          }
        }
      }
      return info
    })
    .catch(() => ({ found: false }))

  PDF_INFO_CACHE.set(key, req)
  if (PDF_INFO_CACHE.size > 40) {
    const firstKey = PDF_INFO_CACHE.keys().next().value
    if (firstKey) {
      PDF_INFO_CACHE.delete(firstKey)
      PDF_INFO_SYNC_CACHE.delete(firstKey)
    }
  }
  return req
}

interface HighlightItem {
  id: string
  page_number: number
  article_so: string
  heading: string
  excerpt: string
  is_primary: boolean
}

interface ElectronicBlock {
  block_id?: string
  level: 'phan' | 'chuong' | 'muc' | 'dieu' | 'para' | string
  so_thu_tu: string
  heading: string
  text: string
  is_highlighted?: boolean
  is_primary?: boolean
  matched_terms?: string[]
}

interface ElectronicPage {
  page_number: number
  blocks: ElectronicBlock[]
}

interface ElectronicDocData {
  document: DocMeta & {
    ngay_ban_hanh?: string
    ngay_hieu_luc?: string
    nam?: number
    tinh_trang_hieu_luc?: string
    linh_vuc?: string
    nguon?: string
    total_articles?: number
  }
  total_pages: number
  match_terms?: string[]
  highlights: HighlightItem[]
  pages: ElectronicPage[]
}

const ELECTRONIC_DOC_CACHE = new Map<string, ElectronicDocData>()

function escapeRegex(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function renderHighlightedText(text: string, terms: string[]) {
  if (!text) return null
  const cleanTerms = Array.from(
    new Set(
      terms
        .map((t) => t.trim())
        .filter((t) => t.length >= 2),
    ),
  )
    .sort((a, b) => b.length - a.length)
    .slice(0, 8)

  if (cleanTerms.length === 0) return text

  const pattern = new RegExp(`(${cleanTerms.map(escapeRegex).join('|')})`, 'gi')
  const parts = text.split(pattern)
  const lowerSet = new Set(cleanTerms.map((t) => t.toLowerCase()))

  return parts.map((part, i) =>
    lowerSet.has(part.toLowerCase()) ? (
      <mark key={i} className="bg-amber-200/90 text-slate-900 rounded px-0.5 font-medium">
        {part}
      </mark>
    ) : (
      part
    ),
  )
}

function ElectronicDocPage({
  page,
  totalPages,
  documentMeta,
  activeFindQuery,
  isHighlightedPage,
  readyToObserve,
  onBecomeVisible,
  registerRef,
}: {
  page: ElectronicPage
  totalPages: number
  documentMeta: ElectronicDocData['document']
  activeFindQuery: string
  isHighlightedPage: boolean
  readyToObserve: boolean
  onBecomeVisible: (pno: number) => void
  registerRef: (pno: number, el: HTMLDivElement | null) => void
}) {
  const containerRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    const el = containerRef.current
    if (!el || !readyToObserve) return

    const activeObserver = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) {
          onBecomeVisible(page.page_number)
        }
      },
      { threshold: 0.3 },
    )
    activeObserver.observe(el)
    return () => activeObserver.disconnect()
  }, [page.page_number, readyToObserve, onBecomeVisible])

  return (
    <div
      ref={(el) => {
        containerRef.current = el
        registerRef(page.page_number, el)
      }}
      className={`mx-auto w-full max-w-[860px] bg-white rounded-lg shadow-md border overflow-hidden transition ${
        isHighlightedPage ? 'border-amber-400 ring-2 ring-amber-300/60' : 'border-slate-300'
      }`}
    >
      <div
        className={`px-4 py-1.5 text-xs font-semibold flex items-center justify-between border-b ${
          isHighlightedPage
            ? 'bg-amber-50 text-slate-900 border-amber-200'
            : 'bg-slate-50 text-slate-600 border-slate-200'
        }`}
      >
        <span>
          Trang {page.page_number} / {totalPages}
        </span>
        {isHighlightedPage && (
          <span className="inline-flex items-center gap-1 text-[11px] font-bold text-red-700">
            <Highlighter className="w-3.5 h-3.5 text-amber-500" />
            Có đoạn trích dẫn
          </span>
        )}
      </div>

      <div className="px-6 py-7 sm:px-10 sm:py-9 text-slate-800 text-[14.5px] leading-relaxed space-y-4">
        {page.page_number === 1 && (
          <div className="border-b border-slate-200 pb-5 mb-5">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-center text-xs sm:text-[13px] mb-5">
              <div>
                <div className="font-bold uppercase text-slate-900">
                  {documentMeta.co_quan_ban_hanh || 'CƠ QUAN BAN HÀNH'}
                </div>
                <div className="w-24 h-0.5 bg-slate-400 mx-auto my-1.5" />
                {documentMeta.so_hieu && (
                  <div className="text-slate-700 font-medium">Số: {documentMeta.so_hieu}</div>
                )}
              </div>
              <div>
                <div className="font-bold uppercase text-slate-900">
                  CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM
                </div>
                <div className="font-semibold text-slate-800 mt-0.5">
                  Độc lập - Tự do - Hạnh phúc
                </div>
                <div className="w-36 h-0.5 bg-slate-400 mx-auto my-1.5" />
                {(documentMeta.ngay_ban_hanh || documentMeta.ngay_hieu_luc) && (
                  <div className="text-[11.5px] text-slate-600 italic mt-1">
                    {documentMeta.ngay_ban_hanh ? `Ban hành: ${documentMeta.ngay_ban_hanh}` : ''}
                    {documentMeta.ngay_ban_hanh && documentMeta.ngay_hieu_luc ? ' • ' : ''}
                    {documentMeta.ngay_hieu_luc ? `Hiệu lực: ${documentMeta.ngay_hieu_luc}` : ''}
                  </div>
                )}
              </div>
            </div>
            <h4 className="text-center font-bold text-base sm:text-lg text-slate-900 uppercase leading-snug">
              {documentMeta.ten}
            </h4>
          </div>
        )}

        {page.blocks.map((blk, idx) => {
          const inlineTerms = [
            ...(blk.matched_terms || []),
            ...(activeFindQuery.trim() ? [activeFindQuery.trim()] : []),
          ]
          if (blk.level === 'phan' || blk.level === 'chuong') {
            return (
              <div key={blk.block_id || idx} className="pt-3 pb-1 text-center">
                <div className="font-bold uppercase text-slate-900 text-[15px]">
                  {renderHighlightedText(blk.heading, inlineTerms)}
                </div>
              </div>
            )
          }
          if (blk.level === 'muc') {
            return (
              <div key={blk.block_id || idx} className="pt-2">
                <div className="font-bold text-slate-900 text-[14.5px]">
                  {renderHighlightedText(blk.heading, inlineTerms)}
                </div>
              </div>
            )
          }
          if (blk.level === 'dieu') {
            return (
              <div
                key={blk.block_id || idx}
                className={
                  blk.is_highlighted
                    ? 'bg-amber-50 border-l-4 border-l-red-700 border border-amber-300 rounded-r-lg p-3.5 shadow-sm'
                    : 'py-1'
                }
              >
                {blk.heading && (
                  <div className="font-bold text-slate-900 mb-1.5">
                    {renderHighlightedText(blk.heading, inlineTerms)}
                  </div>
                )}
                {blk.text && (
                  <div className="whitespace-pre-line text-slate-800">
                    {renderHighlightedText(blk.text, inlineTerms)}
                  </div>
                )}
              </div>
            )
          }
          return (
            <div
              key={blk.block_id || idx}
              className={
                blk.is_highlighted
                  ? 'bg-amber-50 border-l-4 border-l-red-700 border border-amber-300 rounded-r-lg p-3.5 whitespace-pre-line'
                  : 'whitespace-pre-line text-slate-800'
              }
            >
              {renderHighlightedText(blk.text || blk.heading, inlineTerms)}
            </div>
          )
        })}
      </div>
    </div>
  )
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
  pdf_variant?: 'official' | 'unicode'
  official_pdf_url?: string
  chinhphu_page_url?: string
  total_pages?: number
  is_scanned?: boolean
  has_estimated?: boolean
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
  readyToObserve,
  onBecomeVisible,
  registerRef,
}: {
  pageNumber: number
  totalPages: number
  documentId: number
  queryParamsStr: string
  isHighlightedPage: boolean
  forceLoad: boolean
  readyToObserve: boolean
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
    if (!el || !readyToObserve) return

    const loadObserver = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) {
          setShouldLoad(true)
        }
      },
      { rootMargin: '700px 0px' },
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
  }, [pageNumber, readyToObserve, onBecomeVisible])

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
  const syncInit = getCachedOfficialPdfInfoSync(documentId, articles)
  const initHits = syncInit?.highlights || []
  const initTarget =
    (initialArticle &&
      initHits.find((h) => (h.article_so || '').toLowerCase() === initialArticle.toLowerCase())) ||
    initHits[0]

  const [docMeta, setDocMeta] = useState<DocMeta | null>(syncInit?.document || null)
  const [pdfInfo, setPdfInfo] = useState<OfficialPdfInfo | null>(syncInit)
  const [electronicDoc, setElectronicDoc] = useState<ElectronicDocData | null>(null)
  const [loading, setLoading] = useState(!syncInit)
  const [activeHighlightId, setActiveHighlightId] = useState<string | null>(initTarget?.id || null)
  const [visiblePage, setVisiblePage] = useState(initTarget?.page_number || 1)
  const [initialJumpDone, setInitialJumpDone] = useState(false)
  const [findQuery, setFindQuery] = useState('')
  const [findLoading, setFindLoading] = useState(false)
  const [findResults, setFindResults] = useState<
    { page_number: number; count: number; snippet: string; article_so?: string }[] | null
  >(null)

  const pageRefs = useRef<Record<number, HTMLDivElement | null>>({})
  const findInputRef = useRef<HTMLInputElement | null>(null)

  // Chỉ truyền danh sách Điều trích dẫn (kèm đúng pdf_variant để trang PNG khớp 100% với page_number của official-pdf-info!)
  const pageImgParamsStr = useMemo(() => {
    const params = new URLSearchParams()
    const cleanArts = Array.from(new Set(articles.map((a) => a.trim()).filter(Boolean)))
    if (cleanArts.length > 0) params.set('articles', cleanArts.join(','))
    if (pdfInfo?.pdf_variant) params.set('variant', pdfInfo.pdf_variant)
    return params.toString()
  }, [articles.join(','), pdfInfo?.pdf_variant])

  const queryParamsStr = useMemo(() => {
    const params = new URLSearchParams()
    const cleanArts = Array.from(new Set(articles.map((a) => a.trim()).filter(Boolean)))
    if (cleanArts.length > 0) params.set('articles', cleanArts.join(','))
    return params.toString()
  }, [articles.join(',')])

  const pagesParamsStr = useMemo(() => {
    const params = new URLSearchParams()
    const cleanArts = Array.from(new Set(articles.map((a) => a.trim()).filter(Boolean)))
    if (cleanArts.length > 0) params.set('articles', cleanArts.join(','))
    const cleanQ = (query || '').trim()
    if (cleanQ) params.set('q', cleanQ)
    return params.toString()
  }, [articles.join(','), query])

  useEffect(() => {
    let cancelled = false

    const loadElectronicFallback = async (): Promise<ElectronicDocData | null> => {
      const cacheKey = `${documentId}:${pagesParamsStr}`
      const mem = ELECTRONIC_DOC_CACHE.get(cacheKey)
      if (mem) return mem
      try {
        const res = await fetch(`/api/chat/document/${documentId}/pages?${pagesParamsStr}`)
        if (!res.ok) return null
        const data: ElectronicDocData = await res.json()
        ELECTRONIC_DOC_CACHE.set(cacheKey, data)
        if (ELECTRONIC_DOC_CACHE.size > 30) {
          const oldest = ELECTRONIC_DOC_CACHE.keys().next().value
          if (oldest) ELECTRONIC_DOC_CACHE.delete(oldest)
        }
        return data
      } catch {
        return null
      }
    }

    const applyHighlightsTarget = (hits: HighlightItem[]) => {
      if (hits.length > 0) {
        const target =
          (initialArticle &&
            hits.find((h) => (h.article_so || '').toLowerCase() === initialArticle.toLowerCase())) ||
          hits[0]
        setActiveHighlightId(target.id)
        setVisiblePage(target.page_number)
      } else {
        setActiveHighlightId(null)
        setVisiblePage(1)
      }
    }

    const cached = getCachedOfficialPdfInfoSync(documentId, articles)
    if (cached && cached.found) {
      if (cached.document) setDocMeta(cached.document)
      setPdfInfo(cached)
      setElectronicDoc(null)
      applyHighlightsTarget(cached.highlights || [])
      setLoading(false)
      setInitialJumpDone(false)
      return () => {
        cancelled = true
      }
    }

    setElectronicDoc(null)
    setLoading(true)
    setInitialJumpDone(false)

    // Dùng cache prefetch (nếu đang tải nền lúc AI trả lời -> dùng chung promise, không gọi lại!)
    prefetchOfficialPdfInfo(documentId, articles)
      .then(async (info: OfficialPdfInfo) => {
        if (cancelled) return
        if (info.document) setDocMeta(info.document)
        setPdfInfo(info)
        if (info.found) {
          applyHighlightsTarget(info.highlights || [])
          return
        }
        // Fallback sang Bản điện tử CSDL khi môi trường (vd. Vercel Serverless) không có PDF chính gốc cục bộ
        const elec = await loadElectronicFallback()
        if (cancelled || !elec) return
        setElectronicDoc(elec)
        if (elec.document) setDocMeta(elec.document)
        applyHighlightsTarget(elec.highlights || [])
      })
      .catch(async () => {
        if (cancelled) return
        setPdfInfo({ found: false })
        const elec = await loadElectronicFallback()
        if (cancelled || !elec) return
        setElectronicDoc(elec)
        if (elec.document) setDocMeta(elec.document)
        applyHighlightsTarget(elec.highlights || [])
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [documentId, queryParamsStr, pagesParamsStr, initialArticle])

  const handleCtrlFSearch = async (e: React.FormEvent) => {
    e.preventDefault()
    const q = findQuery.trim()
    if (!q) {
      setFindResults(null)
      return
    }
    if (!pdfInfo?.found && electronicDoc) {
      const qLow = q.toLowerCase()
      const matches: { page_number: number; count: number; snippet: string; article_so?: string }[] = []
      for (const p of electronicDoc.pages) {
        for (const blk of p.blocks) {
          const full = `${blk.heading || ''} ${blk.text || ''}`.trim()
          const fullLow = full.toLowerCase()
          const pos = fullLow.indexOf(qLow)
          if (pos === -1) continue
          let count = 0
          let idx = pos
          while (idx !== -1) {
            count += 1
            idx = fullLow.indexOf(qLow, idx + qLow.length)
          }
          const snippet = full
            .slice(Math.max(0, pos - 40), pos + q.length + 140)
            .replace(/\s+/g, ' ')
            .trim()
          matches.push({
            page_number: p.page_number,
            count,
            snippet,
            article_so: blk.level === 'dieu' ? blk.so_thu_tu : undefined,
          })
          if (matches.length >= 20) break
        }
        if (matches.length >= 20) break
      }
      setFindResults(matches)
      if (matches.length > 0) {
        scrollToPage(matches[0].page_number)
      }
      return
    }
    setFindLoading(true)
    try {
      const r = await fetch(`/api/chat/document/${documentId}/search?q=${encodeURIComponent(q)}`)
      const data = await r.json()
      const matches = data?.matches || []
      setFindResults(matches)
      if (matches.length > 0) {
        scrollToPage(matches[0].page_number)
      }
    } catch {
      setFindResults([])
    } finally {
      setFindLoading(false)
    }
  }

  // Nếu PDF scan đang dùng trang ước lượng trong lúc OCR nền chạy -> tự cập nhật lại 1 lần sau 2.5s để nhảy đúng trang & hiện vệt vàng
  useEffect(() => {
    if (!pdfInfo?.has_estimated) return
    const timer = setTimeout(() => {
      fetch(`/api/chat/document/${documentId}/official-pdf-info?${queryParamsStr}`)
        .then((r) => (r.ok ? r.json() : null))
        .then((fresh: OfficialPdfInfo | null) => {
          if (fresh?.found && !fresh.has_estimated) {
            setPdfInfo(fresh)
            const hits = fresh.highlights || []
            const target =
              (initialArticle &&
                hits.find((h) => (h.article_so || '').toLowerCase() === initialArticle.toLowerCase())) ||
              hits[0]
            if (target) {
              setActiveHighlightId(target.id)
              setVisiblePage(target.page_number)
              setTimeout(() => {
                pageRefs.current[target.page_number]?.scrollIntoView({ behavior: 'smooth', block: 'start' })
              }, 80)
            }
          }
        })
        .catch(() => {})
    }, 2500)
    return () => clearTimeout(timer)
  }, [pdfInfo?.has_estimated, documentId, queryParamsStr, initialArticle])

  const isElectronicMode = Boolean(!pdfInfo?.found && electronicDoc)
  const hasElectronicPages = Boolean(
    isElectronicMode && electronicDoc && electronicDoc.pages.some((p) => p.blocks.length > 0),
  )
  const highlights = isElectronicMode ? electronicDoc?.highlights || [] : pdfInfo?.highlights || []
  const highlightedPageSet = useMemo(() => new Set(highlights.map((h) => h.page_number)), [highlights])
  const totalPages = isElectronicMode ? electronicDoc?.total_pages || 0 : pdfInfo?.total_pages || 0
  const pageNumbers = useMemo(
    () => Array.from({ length: totalPages }, (_, i) => i + 1),
    [totalPages],
  )

  // Tự động cuộn thẳng tới trang chứa Điều trích dẫn đầu tiên sau khi mount danh sách trang
  useEffect(() => {
    if (!loading && (pdfInfo?.found || hasElectronicPages) && !initialJumpDone) {
      const targetPage =
        (activeHighlightId && highlights.find((h) => h.id === activeHighlightId)?.page_number) ||
        highlights[0]?.page_number ||
        1
      if (targetPage > 1) {
        setTimeout(() => {
          pageRefs.current[targetPage]?.scrollIntoView({ behavior: 'auto', block: 'start' })
        }, 80)
      }
      setInitialJumpDone(true)
    }
  }, [loading, pdfInfo, hasElectronicPages, highlights, activeHighlightId, initialJumpDone])

  // Đóng modal bằng Escape & hỗ trợ phím tắt Ctrl+F nhảy thẳng vào ô tìm kiếm trong văn bản
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f') {
        e.preventDefault()
        findInputRef.current?.focus()
        findInputRef.current?.select()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const scrollToPage = (pageNum: number, highlightId?: string) => {
    if (highlightId) setActiveHighlightId(highlightId)
    setVisiblePage(pageNum)
    pageRefs.current[pageNum]?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  const pdfDownloadHref = `/api/chat/document/${documentId}/pdf?${queryParamsStr}`
  const sourceUrl = pdfInfo?.official_pdf_url || pdfInfo?.chinhphu_page_url || docMeta?.url
  const isOfficialPortalSource =
    pdfInfo?.source === 'congbao.chinhphu.vn' ||
    pdfInfo?.source === 'vanban.chinhphu.vn' ||
    Boolean(pdfInfo?.official_pdf_url && /\.pdf(\?|$)/i.test(pdfInfo.official_pdf_url))
  const isViewingOfficialFile = isOfficialPortalSource && pdfInfo?.pdf_variant !== 'unicode'

  return createPortal(
    <div className="fixed inset-0 !m-0 bg-slate-900/75 backdrop-blur-sm z-[100] flex items-center justify-center p-2 sm:p-4">
      <div className="bg-white rounded-2xl w-full max-w-[1320px] h-[94vh] shadow-2xl border border-slate-300 flex flex-col overflow-hidden">
        {/* Top Toolbar — Bảng màu thống nhất: Đen, Đỏ, Xanh, Trắng, Vàng */}
        <div className="bg-slate-900 text-white px-5 py-3.5 flex flex-wrap items-center justify-between gap-3 shrink-0 border-b border-slate-800">
          <div className="flex items-center gap-3 min-w-0 flex-1">
            <div className="w-9 h-9 rounded-lg bg-red-700 flex items-center justify-center shrink-0">
              <Landmark className="w-5 h-5 text-amber-300" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                {isViewingOfficialFile ? (
                  <span className="text-[11px] font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-red-700 text-white">
                    Bản PDF chính gốc
                  </span>
                ) : isOfficialPortalSource ? (
                  <span
                    title="Hiển thị bản điện tử Unicode để highlight chính xác 100%; bấm 'Tải PDF gốc' để tải bản gốc từ Chính phủ/Công báo"
                    className="text-[11px] font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-blue-700 text-white"
                  >
                    Bản tra cứu nhanh
                  </span>
                ) : (
                  <span
                    title="Văn bản được dựng từ toàn văn chính thức trong CSDL Quốc gia (chưa có file PDF scan trên cổng Chính phủ)"
                    className="text-[11px] font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-slate-700 text-slate-100"
                  >
                    Bản điện tử CSDL
                  </span>
                )}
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
              {isOfficialPortalSource ? 'Tải PDF gốc' : 'Tải PDF'}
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
            {/* Thanh tìm nhanh kiểu Ctrl+F bằng code */}
            <form onSubmit={handleCtrlFSearch} className="p-3 border-b border-slate-200 bg-slate-50/70">
              <div className="flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 focus-within:border-blue-600 focus-within:ring-1 focus-within:ring-blue-500">
                <Search className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                <input
                  ref={findInputRef}
                  type="text"
                  value={findQuery}
                  onChange={(e) => {
                    setFindQuery(e.target.value)
                    if (!e.target.value.trim()) setFindResults(null)
                  }}
                  placeholder="Tìm nhanh (Ctrl+F): Điều 22, phạt tiền..."
                  className="flex-1 text-xs bg-transparent text-slate-800 placeholder:text-slate-400 focus:outline-none"
                />
                {findLoading && <Loader2 className="w-3.5 h-3.5 animate-spin text-blue-600 shrink-0" />}
                {findQuery && !findLoading && (
                  <button
                    type="button"
                    onClick={() => {
                      setFindQuery('')
                      setFindResults(null)
                    }}
                    className="text-slate-400 hover:text-slate-700"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
              {findResults !== null && (
                <div className="mt-2 max-h-44 overflow-y-auto space-y-1.5">
                  <div className="text-[11px] font-semibold text-slate-500">
                    Tìm thấy {findResults.length} vị trí:
                  </div>
                  {findResults.length === 0 ? (
                    <div className="text-[11px] text-slate-400">Không tìm thấy từ khóa này trong văn bản.</div>
                  ) : (
                    findResults.map((m, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => scrollToPage(m.page_number)}
                        className="w-full text-left p-2 rounded-lg bg-white hover:bg-blue-50 border border-slate-200 hover:border-blue-300 transition"
                      >
                        <div className="flex items-center justify-between text-[11px] font-bold text-blue-700">
                          <span>Trang {m.page_number}</span>
                          {m.article_so ? <span>Điều {m.article_so}</span> : <span>{m.count} khớp</span>}
                        </div>
                        <p className="text-[11px] text-slate-600 line-clamp-2 mt-0.5">{m.snippet}</p>
                      </button>
                    ))
                  )}
                </div>
              )}
            </form>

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
                  {isElectronicMode
                    ? 'Văn bản này được hiển thị dưới dạng bản điện tử đầy đủ từ CSDL pháp luật. Bạn có thể cuộn dọc ở khung bên phải hoặc dùng ô tìm kiếm (Ctrl+F) ở trên.'
                    : 'Văn bản này được mở ở chế độ xem toàn bộ file PDF chính gốc. Bạn có thể cuộn dọc trực tiếp ở khung bên phải để đọc từng trang.'}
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
                        {h.article_so && (
                          <span className="text-[11px] font-bold px-2 py-0.5 rounded bg-amber-200 text-slate-900">
                            Điều {h.article_so}
                          </span>
                        )}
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
                <p className="text-sm font-medium">Đang tải văn bản pháp luật & đánh dấu đoạn trích dẫn...</p>
              </div>
            ) : pdfInfo?.found && totalPages > 0 ? (
              pageNumbers.map((pno) => (
                <LazyPdfPage
                  key={pno}
                  pageNumber={pno}
                  totalPages={totalPages}
                  documentId={documentId}
                  queryParamsStr={pageImgParamsStr}
                  isHighlightedPage={highlightedPageSet.has(pno)}
                  forceLoad={Math.abs(pno - visiblePage) <= 1 || highlightedPageSet.has(pno)}
                  readyToObserve={initialJumpDone}
                  onBecomeVisible={setVisiblePage}
                  registerRef={(num, el) => {
                    pageRefs.current[num] = el
                  }}
                />
              ))
            ) : hasElectronicPages && electronicDoc ? (
              electronicDoc.pages.map((p) => (
                <ElectronicDocPage
                  key={p.page_number}
                  page={p}
                  totalPages={electronicDoc.total_pages}
                  documentMeta={electronicDoc.document}
                  activeFindQuery={findQuery}
                  isHighlightedPage={highlightedPageSet.has(p.page_number)}
                  readyToObserve={initialJumpDone}
                  onBecomeVisible={setVisiblePage}
                  registerRef={(num, el) => {
                    pageRefs.current[num] = el
                  }}
                />
              ))
            ) : (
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
            )}
          </div>
        </div>
      </div>
    </div>,
    document.body,
  )
}
