import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertTriangle,
  ArrowRight,
  BookOpen,
  Calculator,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FileSearch,
  HelpCircle,
  Landmark,
  LogOut,
  MessageSquare,
  PanelLeft,
  Plus,
  Scale,
  Send,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
} from 'lucide-react'
import {
  AuthUser,
  ChatSessionSummary,
  authFetch,
  deleteChatSession,
  getChatSession,
  listChatSessions,
  logoutUser,
  refreshAuthSession,
  startGoogleLogin,
} from '../api/auth'
import { Citation, RelatedLegalDocument } from '../api/client'
import LegalDocumentViewerModal from '../components/LegalDocumentViewerModal'

function GoogleIcon() {
  return (
    <svg className="w-4 h-4 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
      <path
        fill="#4285F4"
        d="M23.49 12.27c0-.79-.07-1.55-.2-2.27H12v4.3h6.45a5.52 5.52 0 0 1-2.39 3.62v3h3.87c2.26-2.08 3.56-5.15 3.56-8.65z"
      />
      <path
        fill="#34A853"
        d="M12 24c3.24 0 5.96-1.07 7.95-2.91l-3.87-3c-1.07.72-2.45 1.15-4.08 1.15-3.14 0-5.8-2.12-6.75-4.97H1.25v3.1A12 12 0 0 0 12 24z"
      />
      <path
        fill="#FBBC05"
        d="M5.25 14.27A7.22 7.22 0 0 1 4.87 12c0-.79.14-1.56.38-2.27v-3.1H1.25A12 12 0 0 0 0 12c0 1.94.46 3.77 1.25 5.37l4-3.1z"
      />
      <path
        fill="#EA4335"
        d="M12 4.76c1.76 0 3.34.61 4.59 1.8l3.44-3.44C17.95 1.19 15.23 0 12 0A12 12 0 0 0 1.25 6.63l4 3.1C6.2 6.88 8.86 4.76 12 4.76z"
      />
    </svg>
  )
}

interface CalculationResult {
  tool: string
  title: string
  legal_basis: string
  primary_value: number
  primary_display: string
  summary: string
  breakdown: { label: string; value: string }[]
}

interface ClarifyingItem {
  question: string
  quick_options: string[]
}

interface VerificationResult {
  status: 'verified' | 'partial' | 'unverified'
  label: string
  grounding_score: number
  verified_articles: string[]
  unverified_articles: string[]
  warnings: string[]
}

interface ChatMsg {
  id: string
  role: 'user' | 'assistant'
  text: string
  question?: string
  citations?: Citation[]
  relatedDocuments?: RelatedLegalDocument[]
  calculations?: CalculationResult | null
  clarifyingQuestions?: ClarifyingItem[]
  verification?: VerificationResult | null
  keyBadges?: string[]
  matchTerms?: string[]
  mode?: string
}

interface ChatInfo {
  has_data: boolean
  total_documents: number
  total_chunks: number
  mode: string
  domains: string[]
  documents: { id: number; ten: string; so_hieu?: string; linh_vuc?: string }[]
  sample_questions: string[]
}

interface ViewerState {
  documentId: number
  articles: string[]
  initialArticle?: string
  query: string
}

function getSourceHostLabel(url?: string): string {
  if (!url) return 'Nguồn gốc'
  try {
    const host = new URL(url).hostname.replace(/^www\./, '')
    return host || 'Nguồn gốc'
  } catch {
    return 'Nguồn gốc'
  }
}

// Highlight các con số pháp lý quan trọng & Điều/Khoản một cách tinh tế, không gây rối mắt
const KEY_FACT_SOURCE =
  '\\b\\d+(?:[.,]\\d+)?\\s*(?:%|phần trăm|ngày làm việc|ngày|tháng|năm|giờ|tuổi|điểm|triệu đồng|tỷ đồng|đồng|thành viên|cổ đông)\\b|\\bĐiều\\s+\\d+[a-z]?\\b|\\bKhoản\\s+\\d+\\b'
const KEY_FACT_PATTERN = new RegExp(`(${KEY_FACT_SOURCE})`, 'gi')

function RenderRichInline({ text }: { text: string; highlightTerms?: string[] }) {
  // Hỗ trợ cả **bold** lẫn *italic*
  const tokens = text.split(/(\*\*[^*]+\*\*|\*[^*\n]+\*)/g)
  return (
    <>
      {tokens.map((part, idx) => {
        if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
          return (
            <strong key={idx} className="font-semibold text-slate-950">
              {part.slice(2, -2)}
            </strong>
          )
        }
        if (part.startsWith('*') && part.endsWith('*') && part.length > 2) {
          return (
            <em key={idx} className="italic text-slate-700">
              {part.slice(1, -1)}
            </em>
          )
        }
        const segments = part.split(KEY_FACT_PATTERN)
        return (
          <span key={idx}>
            {segments.map((seg, si) => {
              if (!seg) return null
              if (si % 2 === 1) {
                return (
                  <mark
                    key={si}
                    className="bg-amber-100/90 text-amber-950 font-semibold px-1 py-0.5 rounded"
                  >
                    {seg}
                  </mark>
                )
              }
              return <span key={si}>{seg}</span>
            })}
          </span>
        )
      })}
    </>
  )
}

interface ParsedAnswer {
  warnings: string[]
  summary: string[]
  details: string[]
  clarifying: string[]
  followups: string[]
  disclaimer: string
}

function parseStructuredAnswer(text: string): ParsedAnswer {
  const result: ParsedAnswer = {
    warnings: [],
    summary: [],
    details: [],
    clarifying: [],
    followups: [],
    disclaimer: '',
  }
  const lines = text.split('\n')
  let section: 'none' | 'summary' | 'details' | 'clarifying' | 'followups' = 'none'

  for (const raw of lines) {
    const line = raw.trim()
    if (!line || line === '---') continue

    if (line.startsWith('> ')) {
      result.warnings.push(line.slice(2).trim())
      continue
    }

    if (/^\*?Thông tin chỉ mang tính tham khảo/i.test(line)) {
      result.disclaimer = line.replace(/^\*+|\*+$/g, '').trim()
      continue
    }

    if (line.startsWith('### ')) {
      const heading = line.slice(4).trim().toLowerCase()
      if (heading.includes('tóm tắt') || heading.includes('điểm chính')) {
        section = 'summary'
      } else if (heading.includes('chi tiết') || heading.includes('căn cứ')) {
        section = 'details'
      } else if (heading.includes('làm rõ') || heading.includes('bổ sung')) {
        section = 'clarifying'
      } else if (heading.includes('quan tâm') || heading.includes('gợi ý') || heading.includes('liên quan')) {
        section = 'followups'
      } else {
        section = 'details'
      }
      continue
    }

    const isBullet = /^[-*•]\s+|^\d+\.\s+/.test(line)
    const cleanBullet = line.replace(/^[-*•]\s+/, '').replace(/^\d+\.\s+/, '').trim()
    if (section === 'summary') {
      result.summary.push(line)
    } else if (section === 'clarifying') {
      if (cleanBullet && (isBullet || cleanBullet.endsWith('?'))) {
        result.clarifying.push(cleanBullet)
      }
    } else if (section === 'followups') {
      if (cleanBullet && (isBullet || cleanBullet.endsWith('?')) && cleanBullet.length >= 8) {
        result.followups.push(cleanBullet)
      }
    } else {
      result.details.push(line)
    }
  }

  return result
}

function FormattedAnswer({
  text,
  matchTerms = [],
  onSelectFollowup,
  onSelectClarifying,
}: {
  text: string
  matchTerms?: string[]
  onSelectFollowup?: (q: string) => void
  onSelectClarifying?: (prompt: string) => void
}) {
  const parsed = parseStructuredAnswer(text)
  const hasStructured =
    parsed.summary.length > 0 || parsed.clarifying.length > 0 || parsed.followups.length > 0

  const renderLines = (lines: string[]) => (
    <div className="space-y-2.5 text-[15.5px] leading-[1.7] text-slate-800">
      {lines.map((line, i) => {
        if (line.startsWith('- ') || line.startsWith('* ')) {
          return (
            <div key={i} className="flex items-start gap-2.5 pl-0.5">
              <span className="w-2 h-2 rounded-full bg-blue-600 mt-2.5 shrink-0" />
              <div className="flex-1">
                <RenderRichInline text={line.slice(2)} highlightTerms={matchTerms} />
              </div>
            </div>
          )
        }
        return (
          <p key={i}>
            <RenderRichInline text={line} highlightTerms={matchTerms} />
          </p>
        )
      })}
    </div>
  )

  return (
    <div className="space-y-5">
      {/* 0. Cảnh báo hiệu lực (nếu có) */}
      {parsed.warnings.length > 0 && (
        <div className="space-y-1.5">
          {parsed.warnings.map((w, idx) => (
            <div
              key={idx}
              className="px-4 py-2.5 rounded-xl bg-amber-50 border border-amber-200 text-[13.5px] text-amber-900 leading-relaxed"
            >
              {w}
            </div>
          ))}
        </div>
      )}

      {/* 1. Tóm tắt nhanh — Nổi bật nhất, đọc 3 giây hiểu ngay ý chính */}
      {parsed.summary.length > 0 && (
        <div className="rounded-xl bg-blue-50/80 border border-blue-200/80 border-l-4 border-l-blue-600 px-5 py-4">
          <div className="flex items-center gap-2 text-[13px] font-bold uppercase tracking-wide text-blue-900 mb-2">
            <CheckCircle2 className="w-4 h-4 text-blue-600 shrink-0" />
            Kết luận chính
          </div>
          <div className="space-y-2 text-[16.5px] leading-[1.7] text-slate-900">
            {parsed.summary.map((line, idx) => {
              const cleaned = line.replace(/^[-*]\s+/, '')
              return (
                <p key={idx}>
                  <RenderRichInline text={cleaned} highlightTerms={matchTerms} />
                </p>
              )
            })}
          </div>
        </div>
      )}

      {/* 2. Chi tiết theo quy định */}
      {parsed.details.length > 0 && (
        <div>
          {hasStructured && (
            <div className="text-[13px] font-bold uppercase tracking-wide text-slate-500 mb-2.5">
              Chi tiết căn cứ áp dụng
            </div>
          )}
          {renderLines(parsed.details)}
        </div>
      )}

      {/* 3. Câu hỏi làm rõ khi thiếu dữ kiện */}
      {parsed.clarifying.length > 0 && (
        <div className="rounded-xl bg-amber-50/75 border border-amber-200/90 px-4 py-3.5">
          <div className="flex items-center gap-2 text-[13.5px] font-bold text-amber-950 mb-2">
            <HelpCircle className="w-4 h-4 text-amber-600 shrink-0" />
            Để tư vấn chính xác hơn, bạn cho biết thêm:
          </div>
          <div className="space-y-2">
            {parsed.clarifying.map((cq, idx) => (
              <div key={idx} className="flex items-start justify-between gap-2 text-[14.5px] leading-relaxed text-amber-950/90">
                <div className="flex items-start gap-2">
                  <span className="text-amber-600 font-bold">•</span>
                  <span>
                    <RenderRichInline text={cq} />
                  </span>
                </div>
                {onSelectClarifying && (
                  <button
                    type="button"
                    onClick={() => onSelectClarifying(cq)}
                    className="shrink-0 text-xs font-semibold text-amber-800 hover:text-amber-950 bg-amber-200/70 hover:bg-amber-200 px-2.5 py-1 rounded-md transition"
                  >
                    Bổ sung
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 4. Gợi ý câu hỏi liên quan cùng lĩnh vực (bấm hỏi tiếp ngay) */}
      {parsed.followups.length > 0 && (
        <div className="pt-3 border-t border-slate-100">
          <div className="flex items-center gap-1.5 text-[13.5px] font-semibold text-slate-600 mb-2.5">
            <Sparkles className="w-4 h-4 text-indigo-600 shrink-0" />
            Có thể bạn cũng quan tâm
          </div>
          <div className="flex flex-wrap gap-2">
            {parsed.followups.slice(0, 3).map((fq, idx) => (
              <button
                key={idx}
                type="button"
                onClick={() => onSelectFollowup?.(fq)}
                className="group inline-flex items-center gap-1.5 text-left px-3.5 py-2 rounded-xl bg-indigo-50/70 hover:bg-indigo-100 border border-indigo-200/80 text-[13.5px] font-medium text-indigo-950 transition"
              >
                <span>{fq}</span>
                <ArrowRight className="w-3.5 h-3.5 text-indigo-500 group-hover:translate-x-0.5 transition shrink-0" />
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

export default function ChatPage() {
  const [info, setInfo] = useState<ChatInfo | null>(null)
  const [user, setUser] = useState<AuthUser | null>(null)
  const [authReady, setAuthReady] = useState(false)
  const [sessions, setSessions] = useState<ChatSessionSummary[]>([])
  const [activeSessionId, setActiveSessionId] = useState<number | null>(null)
  const [messages, setMessages] = useState<ChatMsg[]>([])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [selectedDomain, setSelectedDomain] = useState('')
  const [selectedDocId, setSelectedDocId] = useState('')
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const [viewer, setViewer] = useState<ViewerState | null>(null)
  const [expandedCitations, setExpandedCitations] = useState<Record<string, boolean>>({})
  const [expandedRelated, setExpandedRelated] = useState<Record<string, boolean>>({})
  const bottomRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const reloadSessions = async () => {
    const list = await listChatSessions()
    setSessions(list)
  }

  useEffect(() => {
    fetch('/api/chat/info')
      .then((r) => r.json())
      .then(setInfo)
      .catch(() => setInfo(null))

    // Làm mới JWT Access Token bằng HttpOnly cookie (hoạt động cả khi reload trang lẫn sau callback Google OAuth)
    refreshAuthSession()
      .then(async (u) => {
        setUser(u)
        if (u) {
          await reloadSessions()
        }
      })
      .finally(() => {
        setAuthReady(true)
        // Dọn query ?auth=success hoặc ?auth_error=... khỏi thanh địa chỉ
        if (window.location.search.includes('auth')) {
          window.history.replaceState({}, document.title, window.location.pathname)
        }
      })
  }, [])

  const handleSelectSession = async (sessionId: number) => {
    if (loading) return
    const detail = await getChatSession(sessionId)
    if (!detail) return
    setActiveSessionId(detail.id)
    let lastUserQ = ''
    setMessages(
      detail.messages.map((m) => {
        if (m.role === 'user') lastUserQ = m.content
        return {
          id: `saved_${m.id}`,
          role: m.role,
          text: m.content,
          question: m.role === 'assistant' ? lastUserQ : undefined,
          citations: m.citations || [],
          keyBadges: m.key_badges || [],
          matchTerms: m.match_terms || [],
          mode: m.mode || undefined,
        }
      }),
    )
  }

  const handleNewChat = () => {
    if (loading) return
    setActiveSessionId(null)
    setMessages([])
  }

  const handleDeleteSession = async (sessionId: number, e: React.MouseEvent) => {
    e.stopPropagation()
    const ok = await deleteChatSession(sessionId)
    if (ok) {
      setSessions((prev) => prev.filter((s) => s.id !== sessionId))
      if (activeSessionId === sessionId) {
        setActiveSessionId(null)
        setMessages([])
      }
    }
  }

  const handleLogout = async () => {
    await logoutUser()
    setUser(null)
    setSessions([])
    setActiveSessionId(null)
    setMessages([])
  }

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  const sendQuestion = async (questionText: string) => {
    const q = questionText.trim()
    if (!q || loading) return

    const userMsg: ChatMsg = { id: `u_${Date.now()}`, role: 'user', text: q }
    const asstId = `a_${Date.now() + 1}`
    setMessages((prev) => [
      ...prev,
      userMsg,
      { id: asstId, role: 'assistant', text: '', question: q, citations: [], keyBadges: [], matchTerms: [] },
    ])
    setInput('')
    setLoading(true)

    const recentHistory = messages
      .filter((m) => m.text && m.text.trim().length > 0)
      .slice(-6)
      .map((m) => ({ role: m.role, content: m.text.slice(0, 400) }))

    try {
      const resp = await authFetch('/api/chat/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question: q,
          history: recentHistory,
          session_id: user ? activeSessionId : null,
          document_id: selectedDocId ? Number(selectedDocId) : null,
          linh_vuc: selectedDomain || null,
          top_k: 5,
          stream: true,
        }),
      })

      if (!resp.ok || !resp.body) {
        throw new Error('Không thể kết nối dịch vụ hỏi đáp.')
      }

      const reader = resp.body.getReader()
      const decoder = new TextDecoder('utf-8')
      let buffer = ''

      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const parts = buffer.split('\n\n')
        buffer = parts.pop() || ''

        for (const part of parts) {
          const line = part.trim()
          if (!line.startsWith('data: ')) continue
          try {
            const ev = JSON.parse(line.slice(6))
            if (ev.type === 'meta') {
              if (ev.session_id && user) {
                setActiveSessionId(ev.session_id)
              }
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === asstId
                    ? {
                        ...m,
                        citations: ev.citations || [],
                        relatedDocuments: ev.related_documents || [],
                        calculations: ev.calculations || null,
                        clarifyingQuestions: ev.clarifying_questions || [],
                        keyBadges: ev.key_badges || [],
                        matchTerms: ev.match_terms || [],
                        mode: ev.mode,
                      }
                    : m,
                ),
              )
            } else if (ev.type === 'token') {
              setMessages((prev) =>
                prev.map((m) => (m.id === asstId ? { ...m, text: m.text + ev.text } : m)),
              )
            } else if (ev.type === 'verification' && ev.verification) {
              setMessages((prev) =>
                prev.map((m) => (m.id === asstId ? { ...m, verification: ev.verification } : m)),
              )
            } else if (ev.type === 'done' && user) {
              reloadSessions()
            }
          } catch {
            // ignore malformed chunk
          }
        }
      }
    } catch (err: any) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === asstId ? { ...m, text: `Lỗi: ${err.message || 'Không thể xử lý câu hỏi.'}` } : m,
        ),
      )
    } finally {
      setLoading(false)
    }
  }

  const openOfficialDocument = (msg: ChatMsg, clickedCitation: Citation) => {
    // Gom toàn bộ các Điều được trích dẫn trong cùng văn bản đó để highlight đa trang!
    const sameDocArticles = (msg.citations || [])
      .filter((c) => c.document_id === clickedCitation.document_id && c.dieu_so)
      .map((c) => c.dieu_so as string)

    setViewer({
      documentId: clickedCitation.document_id,
      articles: Array.from(new Set(sameDocArticles)),
      initialArticle: clickedCitation.dieu_so,
      query: msg.question || '',
    })
  }

  return (
    <div className="h-screen flex overflow-hidden bg-slate-50 text-slate-900">
      {/* Left Sidebar — Full height app rail */}
      <aside
        className={`${
          sidebarOpen ? 'w-72' : 'w-0 overflow-hidden border-r-0'
        } shrink-0 bg-white border-r border-slate-200 flex flex-col transition-all duration-200`}
      >
        {/* Brand header inside sidebar */}
        <div className="h-14 px-4 border-b border-slate-200 flex items-center gap-2.5 shrink-0">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-blue-700 to-indigo-800 flex items-center justify-center shadow-sm shrink-0">
            <Scale className="w-4 h-4 text-white" />
          </div>
          <div className="min-w-0">
            <h1 className="font-bold text-slate-900 text-sm leading-tight truncate">LegalVN</h1>
            <p className="text-[11px] text-slate-500 truncate">Trợ lý Tra cứu Pháp luật</p>
          </div>
        </div>

        {/* New Chat button */}
        <div className="p-3 shrink-0">
          <button
            onClick={handleNewChat}
            className="w-full inline-flex items-center justify-center gap-2 px-3 py-2.5 rounded-xl bg-blue-600 text-white text-sm font-medium hover:bg-blue-700 transition shadow-sm"
          >
            <Plus className="w-4 h-4" />
            Cuộc trò chuyện mới
          </button>
        </div>

        {/* Saved Sessions list */}
        <div className="flex-1 overflow-y-auto px-3 pb-3">
          {user ? (
            <div className="space-y-1">
              <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-400 px-2 py-1.5">
                Lịch sử đã lưu ({sessions.length})
              </div>
              {sessions.length === 0 ? (
                <div className="px-2.5 py-4 text-center rounded-xl bg-slate-50 border border-dashed border-slate-200">
                  <MessageSquare className="w-5 h-5 text-slate-300 mx-auto mb-1.5" />
                  <p className="text-xs text-slate-500 leading-relaxed">
                    Chưa có phiên trò chuyện nào. Hãy đặt câu hỏi để tự động lưu.
                  </p>
                </div>
              ) : (
                sessions.map((s) => (
                  <div
                    key={s.id}
                    onClick={() => handleSelectSession(s.id)}
                    className={`group flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl cursor-pointer text-xs transition ${
                      activeSessionId === s.id
                        ? 'bg-blue-50 text-blue-900 font-semibold border border-blue-200'
                        : 'text-slate-700 hover:bg-slate-100 border border-transparent'
                    }`}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <MessageSquare className="w-3.5 h-3.5 shrink-0 text-slate-400" />
                      <span className="truncate">{s.title}</span>
                    </div>
                    <button
                      onClick={(e) => handleDeleteSession(s.id, e)}
                      title="Xóa cuộc trò chuyện"
                      className="opacity-0 group-hover:opacity-100 text-slate-400 hover:text-red-600 p-1 rounded-lg hover:bg-red-50 transition"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))
              )}
            </div>
          ) : (
            <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-600 space-y-3">
              <p className="leading-relaxed">
                Đăng nhập bằng tài khoản <strong>Google</strong> để tự động lưu và xem lại các phiên trò chuyện của bạn.
              </p>
              <button
                onClick={startGoogleLogin}
                className="w-full inline-flex items-center justify-center gap-2 px-3 py-2 rounded-lg bg-white border border-slate-300 text-slate-800 font-medium hover:bg-slate-100 transition shadow-sm"
              >
                <GoogleIcon />
                Đăng nhập với Google
              </button>
            </div>
          )}
        </div>

        {/* Sidebar Footer: User Profile + Admin Link */}
        <div className="border-t border-slate-200 p-3 space-y-2 shrink-0 bg-slate-50/70">
          {authReady && (
            user ? (
              <div className="flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl bg-white border border-slate-200">
                <div className="flex items-center gap-2 min-w-0">
                  {user.avatar_url ? (
                    <img
                      src={user.avatar_url}
                      alt={user.name}
                      className="w-7 h-7 rounded-full object-cover shrink-0"
                      referrerPolicy="no-referrer"
                    />
                  ) : (
                    <div className="w-7 h-7 rounded-full bg-blue-600 text-white text-xs font-bold flex items-center justify-center shrink-0">
                      {(user.name || user.email).charAt(0).toUpperCase()}
                    </div>
                  )}
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-slate-800 truncate">{user.name || user.email}</div>
                    <div className="text-[10px] text-slate-500 truncate">{user.email}</div>
                  </div>
                </div>
                <button
                  onClick={handleLogout}
                  title="Đăng xuất"
                  className="p-1.5 rounded-lg text-slate-400 hover:text-red-600 hover:bg-red-50 transition shrink-0"
                >
                  <LogOut className="w-4 h-4" />
                </button>
              </div>
            ) : (
              <button
                onClick={startGoogleLogin}
                className="w-full inline-flex items-center justify-center gap-2 px-3 py-2 rounded-xl bg-white border border-slate-300 text-slate-800 text-xs font-medium hover:bg-slate-100 transition shadow-sm"
              >
                <GoogleIcon />
                Đăng nhập với Google
              </button>
            )
          )}

          <Link
            to="/admin"
            className="w-full inline-flex items-center justify-center gap-2 px-3 py-2 rounded-xl bg-slate-900 text-white text-xs font-medium hover:bg-slate-800 transition"
          >
            <Settings className="w-3.5 h-3.5" />
            Trang Quản trị
          </Link>
        </div>
      </aside>

      {/* Right Main Chat Workspace */}
      <div className="flex-1 flex flex-col min-w-0 h-screen">
        {/* Single Compact Top Bar (Toggle + Filters + Corpus Stats) */}
        <header className="h-14 bg-white border-b border-slate-200 px-4 flex items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              onClick={() => setSidebarOpen((v) => !v)}
              title={sidebarOpen ? 'Thu gọn thanh bên' : 'Mở thanh bên'}
              className="p-2 rounded-lg text-slate-500 hover:text-slate-900 hover:bg-slate-100 transition shrink-0"
            >
              <PanelLeft className="w-4 h-4" />
            </button>

            <select
              value={selectedDomain}
              onChange={(e) => setSelectedDomain(e.target.value)}
              className="border border-slate-200 rounded-lg px-2.5 py-1.5 text-xs bg-slate-50 hover:bg-white text-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              <option value="">Tất cả lĩnh vực</option>
              {(info?.domains || []).map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>

            <select
              value={selectedDocId}
              onChange={(e) => setSelectedDocId(e.target.value)}
              className="border border-slate-200 rounded-lg px-2.5 py-1.5 text-xs bg-slate-50 hover:bg-white text-slate-700 max-w-[220px] sm:max-w-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              <option value="">Tất cả văn bản luật</option>
              {(info?.documents || []).map((doc) => (
                <option key={doc.id} value={doc.id}>
                  {doc.ten} {doc.so_hieu ? `(${doc.so_hieu})` : ''}
                </option>
              ))}
            </select>
          </div>

          <div className="hidden lg:flex items-center gap-2 text-xs text-slate-500 shrink-0">
            {info?.has_data && (
              <span className="px-2.5 py-1 rounded-full bg-slate-100 text-slate-600 font-medium">
                {info.total_documents} văn bản • {info.total_chunks} đoạn luật
              </span>
            )}
          </div>
        </header>

        {/* Scrollable Messages Viewport */}
        <main className="flex-1 overflow-y-auto px-4 sm:px-8 py-6">
          <div className="max-w-6xl mx-auto w-full flex flex-col min-h-full">
            {info && !info.has_data && (
              <div className="bg-white border border-blue-200 rounded-2xl p-6 text-center shadow-sm mb-6">
                <BookOpen className="w-10 h-10 text-blue-600 mx-auto mb-2" />
                <h2 className="font-semibold text-slate-800 text-lg">Chưa có văn bản luật nào trong hệ thống</h2>
                <p className="text-sm text-slate-600 mt-1">
                  Vui lòng vào Trang Quản trị để crawl dữ liệu từ nguồn chính thống hoặc bấm nạp bộ luật mẫu offline.
                </p>
                <Link
                  to="/admin"
                  className="mt-4 inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 text-white text-sm font-medium hover:bg-blue-700"
                >
                  Đi tới Trang Quản trị
                </Link>
              </div>
            )}

            {messages.length === 0 ? (
              <div className="my-auto py-8">
                <div className="text-center mb-7">
                  <div className="w-12 h-12 rounded-2xl bg-gradient-to-br from-blue-700 to-indigo-800 flex items-center justify-center shadow-md mx-auto mb-4">
                    <Scale className="w-6 h-6 text-white" />
                  </div>
                  <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-blue-100 text-blue-700 text-xs font-semibold mb-2.5">
                    <Sparkles className="w-3.5 h-3.5" /> Trả lời nổi bật trọng tâm • Highlight đa trang trên văn bản Quốc hội
                  </div>
                  <h2 className="text-2xl font-bold text-slate-900">
                    Bạn muốn tra cứu quy định pháp luật nào?
                  </h2>
                  <p className="text-sm text-slate-500 mt-1.5">
                    Hỏi tự nhiên bằng văn nói đời thường — hệ thống tự tìm đúng Điều/Khoản và trích dẫn văn bản gốc.
                  </p>
                </div>

                <div className="grid sm:grid-cols-2 gap-3">
                  {(info?.sample_questions || []).slice(0, 6).map((sq, idx) => (
                    <button
                      key={idx}
                      onClick={() => sendQuestion(sq)}
                      className="text-left p-4 rounded-2xl bg-white border border-slate-200 hover:border-blue-400 hover:shadow-md text-sm text-slate-700 leading-relaxed transition"
                    >
                      {sq}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="space-y-6 pb-4">
                {messages.map((m) => (
                  <div
                    key={m.id}
                    className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}
                  >
                    {m.role === 'user' ? (
                      <div className="max-w-[82%] rounded-2xl rounded-br-sm px-5 py-3.5 text-[15.5px] bg-gradient-to-r from-blue-600 to-indigo-600 text-white shadow-sm leading-relaxed">
                        {m.text}
                      </div>
                    ) : (
                      <div className="w-full bg-white border border-slate-200 rounded-2xl shadow-sm overflow-hidden">
                        {/* Assistant Card Header */}
                        <div className="px-5 py-3 bg-gradient-to-r from-slate-900 to-blue-950 text-white flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2 text-xs font-semibold">
                            <Scale className="w-4 h-4 text-amber-300" />
                            <span>Kết quả tra cứu pháp lý</span>
                          </div>
                          <div className="flex items-center gap-2 flex-wrap">
                            {m.verification && (
                              <span
                                title={
                                  m.verification.verified_articles?.length
                                    ? `Đã xác minh: ${m.verification.verified_articles.join(', ')}`
                                    : m.verification.label
                                }
                                className={`inline-flex items-center gap-1 text-[11px] font-semibold px-2.5 py-0.5 rounded-full border ${
                                  m.verification.status === 'verified'
                                    ? 'bg-blue-600/30 text-blue-100 border-blue-400/50'
                                    : m.verification.status === 'partial'
                                      ? 'bg-amber-500/25 text-amber-200 border-amber-400/50'
                                      : 'bg-red-600/30 text-red-100 border-red-400/50'
                                }`}
                              >
                                {m.verification.status === 'verified' ? (
                                  <ShieldCheck className="w-3.5 h-3.5 text-amber-300" />
                                ) : (
                                  <ShieldAlert className="w-3.5 h-3.5 text-amber-300" />
                                )}
                                {m.verification.label}
                              </span>
                            )}
                            <span className="text-[11px] px-2.5 py-0.5 rounded-full bg-white/15 text-blue-100">
                              {m.mode === 'gemini'
                                ? 'Gemini Legal RAG'
                                : m.mode === 'claude'
                                  ? 'Claude RAG'
                                  : 'Trích xuất căn cứ trực tiếp'}
                            </span>
                          </div>
                        </div>

                        {/* Highlighted Key Facts Banner */}
                        {m.keyBadges && m.keyBadges.length > 0 && (
                          <div className="px-5 py-3 bg-amber-50/90 border-b border-amber-200/80 flex flex-wrap items-center gap-2">
                            <span className="text-[11px] font-bold uppercase tracking-wide text-amber-900">
                              Thông tin nổi bật:
                            </span>
                            {m.keyBadges.map((b, i) => (
                              <span
                                key={i}
                                className="px-2.5 py-0.5 rounded-full bg-amber-200 text-amber-950 text-xs font-bold border border-amber-300 shadow-sm"
                              >
                                {b}
                              </span>
                            ))}
                          </div>
                        )}

                        {/* Formatted Answer Body */}
                        <div className="p-5">
                          {/* Plan 2: Thẻ kết quả tính toán pháp lý chính xác (Python Calculator Tool) */}
                          {m.calculations && (
                            <div className="mb-4 rounded-xl border border-blue-200 bg-white overflow-hidden shadow-sm">
                              <div className="px-4 py-2.5 bg-blue-700 text-white flex items-center justify-between gap-2">
                                <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wide">
                                  <Calculator className="w-4 h-4 text-amber-300" />
                                  {m.calculations.title}
                                </div>
                                <span className="text-sm font-extrabold text-amber-300">
                                  {m.calculations.primary_display}
                                </span>
                              </div>
                              <div className="divide-y divide-slate-100 px-4 py-1.5 text-[14px]">
                                {m.calculations.breakdown.map((row, idx) => (
                                  <div key={idx} className="py-2 flex items-start justify-between gap-4">
                                    <span className="text-slate-600">{row.label}</span>
                                    <span className="font-semibold text-slate-900 text-right">{row.value}</span>
                                  </div>
                                ))}
                              </div>
                              <div className="px-4 py-2 bg-slate-50 border-t border-slate-100 text-xs text-slate-500">
                                Căn cứ tính toán: {m.calculations.legal_basis}
                              </div>
                            </div>
                          )}

                          {/* Plan 2: Cảnh báo nếu Citation Verifier phát hiện điều luật ngoài nguồn */}
                          {m.verification?.warnings && m.verification.warnings.length > 0 && (
                            <div className="mb-4 px-4 py-2.5 rounded-xl bg-red-50 border border-red-200 text-xs text-red-800 space-y-1">
                              {m.verification.warnings.map((w, idx) => (
                                <div key={idx} className="flex items-center gap-1.5 font-medium">
                                  <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
                                  <span>{w}</span>
                                </div>
                              ))}
                            </div>
                          )}

                          {m.text ? (
                            <FormattedAnswer
                              text={m.text}
                              matchTerms={m.matchTerms}
                              onSelectFollowup={(fq) => {
                                if (!loading) sendQuestion(fq)
                              }}
                              onSelectClarifying={(cq) => {
                                setInput(`Về ý "${cq.replace(/[?？]+$/, '')}": `)
                                setTimeout(() => inputRef.current?.focus(), 50)
                              }}
                            />
                          ) : (
                            <div className="text-sm text-slate-400 animate-pulse">
                              Đang tra cứu căn cứ pháp lý và tổng hợp câu trả lời...
                            </div>
                          )}

                          {/* Plan 2: Chip chọn nhanh dữ kiện còn thiếu (Clarifier) */}
                          {m.clarifyingQuestions && m.clarifyingQuestions.length > 0 && (
                            <div className="mt-4 rounded-xl bg-amber-50/80 border border-amber-200 px-4 py-3.5 space-y-2.5">
                              <div className="flex items-center gap-2 text-[13.5px] font-bold text-slate-900">
                                <HelpCircle className="w-4 h-4 text-amber-600 shrink-0" />
                                Chọn nhanh tình huống của bạn để tra cứu chính xác hơn:
                              </div>
                              {m.clarifyingQuestions.map((cq, qi) => (
                                <div key={qi} className="space-y-1.5">
                                  <div className="text-[13.5px] font-medium text-slate-800">{cq.question}</div>
                                  <div className="flex flex-wrap gap-2">
                                    {cq.quick_options.map((opt, oi) => (
                                      <button
                                        key={oi}
                                        type="button"
                                        disabled={loading}
                                        onClick={() => sendQuestion(`${m.question || ''} — ${opt}`)}
                                        className="px-3 py-1.5 rounded-lg bg-white hover:bg-blue-700 hover:text-white border border-amber-300 hover:border-blue-700 text-xs font-semibold text-slate-900 transition shadow-sm"
                                      >
                                        {opt}
                                      </button>
                                    ))}
                                  </div>
                                </div>
                              ))}
                            </div>
                          )}

                          {/* Compact Collapsible Legal Source Citations */}
                          {m.citations && m.citations.length > 0 && (() => {
                            const showAllCit = Boolean(expandedCitations[m.id])
                            const visibleCitations = showAllCit ? m.citations : m.citations.slice(0, 2)
                            const hiddenCount = m.citations.length - visibleCitations.length
                            return (
                              <div className="mt-5 pt-4 border-t border-slate-200">
                                <div className="flex items-center justify-between mb-3">
                                  <div className="flex items-center gap-2 text-[13.5px] font-bold uppercase tracking-wide text-slate-800">
                                    <Landmark className="w-4 h-4 text-blue-700" />
                                    Căn cứ pháp lý trích dẫn ({m.citations.length})
                                  </div>
                                  <span className="text-xs text-slate-500 hidden sm:inline">
                                    Bấm để mở file PDF chính gốc & xem đoạn highlight
                                  </span>
                                </div>

                                <div className="grid sm:grid-cols-2 gap-3">
                                  {visibleCitations.map((c, i) => (
                                    <div
                                      key={c.chunk_id}
                                      className="group rounded-xl border border-slate-200 hover:border-blue-400 bg-slate-50/70 hover:bg-blue-50/30 p-4 transition flex flex-col justify-between gap-3"
                                    >
                                      <div>
                                        <div className="flex items-center justify-between gap-2">
                                          <span className="inline-flex items-center gap-1 text-xs font-bold uppercase px-2.5 py-0.5 rounded bg-blue-100 text-blue-800">
                                            [{i + 1}] {c.co_quan_ban_hanh || 'Pháp luật'}
                                          </span>
                                          {c.so_hieu && (
                                            <span className="text-xs font-mono font-semibold text-slate-600">{c.so_hieu}</span>
                                          )}
                                        </div>
                                        <div className="font-bold text-[14.5px] text-slate-900 mt-2 leading-snug line-clamp-2">
                                          {c.citation}
                                        </div>
                                        <p className="text-[14px] text-slate-700 mt-1.5 line-clamp-2 leading-relaxed">
                                          {c.key_excerpt || c.snippet}
                                        </p>
                                      </div>

                                      <div className="flex items-center justify-between pt-2.5 border-t border-slate-200/70 gap-2">
                                        <button
                                          onClick={() => openOfficialDocument(m, c)}
                                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-400 hover:bg-amber-500 text-slate-950 font-semibold text-[13px] transition shadow-sm"
                                        >
                                          <FileSearch className="w-4 h-4" />
                                          Mở văn bản
                                        </button>
                                        {c.url && (
                                          <a
                                            href={c.url}
                                            target="_blank"
                                            rel="noreferrer"
                                            className="inline-flex items-center gap-1 text-xs text-blue-700 hover:underline truncate max-w-[160px]"
                                          >
                                            {getSourceHostLabel(c.url)} <ExternalLink className="w-3.5 h-3.5 shrink-0" />
                                          </a>
                                        )}
                                      </div>
                                    </div>
                                  ))}
                                </div>

                                {m.citations.length > 2 && (
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setExpandedCitations((prev) => ({ ...prev, [m.id]: !showAllCit }))
                                    }
                                    className="mt-3 inline-flex items-center gap-1 text-[13.5px] font-semibold text-blue-700 hover:text-blue-900"
                                  >
                                    {showAllCit ? (
                                      <>
                                        Thu gọn nguồn trích dẫn <ChevronUp className="w-3.5 h-3.5" />
                                      </>
                                    ) : (
                                      <>
                                        Xem thêm {hiddenCount} căn cứ pháp lý khác <ChevronDown className="w-3.5 h-3.5" />
                                      </>
                                    )}
                                  </button>
                                )}
                              </div>
                            )
                          })()}

                          {/* Văn bản hướng dẫn / sửa đổi liên quan (Legal Graph — thu gọn mặc định cho gọn mắt) */}
                          {m.relatedDocuments && m.relatedDocuments.length > 0 && (() => {
                            const showRel = Boolean(expandedRelated[m.id])
                            return (
                              <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50/70 overflow-hidden">
                                <button
                                  type="button"
                                  onClick={() =>
                                    setExpandedRelated((prev) => ({ ...prev, [m.id]: !showRel }))
                                  }
                                  className="w-full px-3.5 py-2.5 flex items-center justify-between text-xs font-semibold text-slate-700 hover:bg-slate-100/80 transition"
                                >
                                  <span className="inline-flex items-center gap-1.5">
                                    <BookOpen className="w-3.5 h-3.5 text-blue-600" />
                                    Văn bản hướng dẫn & sửa đổi liên quan ({m.relatedDocuments.length})
                                  </span>
                                  {showRel ? (
                                    <ChevronUp className="w-4 h-4 text-slate-400" />
                                  ) : (
                                    <ChevronDown className="w-4 h-4 text-slate-400" />
                                  )}
                                </button>
                                {showRel && (
                                  <div className="px-3.5 pb-3 pt-1 space-y-2 border-t border-slate-200/70">
                                    {m.relatedDocuments.map((rel) => (
                                      <div
                                        key={`${rel.relation_id}-${rel.so_hieu}-${rel.direction}`}
                                        className="flex items-start justify-between gap-3 rounded-lg bg-white border border-slate-200/80 px-3 py-2 text-xs"
                                      >
                                        <div className="min-w-0">
                                          <div className="flex flex-wrap items-center gap-1.5">
                                            <span
                                              className={`px-2 py-0.5 rounded font-semibold text-[10px] uppercase ${
                                                rel.relation_type === 'replaces'
                                                  ? 'bg-red-100 text-red-700'
                                                  : rel.relation_type === 'amends'
                                                    ? 'bg-amber-100 text-amber-800'
                                                    : 'bg-blue-100 text-blue-700'
                                              }`}
                                            >
                                              {rel.relation_label}
                                            </span>
                                            <span className="font-mono text-[11px] font-semibold text-slate-700">
                                              {rel.so_hieu}
                                            </span>
                                          </div>
                                          <div className="font-medium text-slate-900 mt-1">{rel.ten}</div>
                                          {rel.note && (
                                            <p className="text-[11px] text-slate-500 mt-0.5 leading-relaxed">
                                              {rel.note}
                                            </p>
                                          )}
                                        </div>
                                        {rel.is_in_database && rel.document_id && (
                                          <button
                                            onClick={() =>
                                              setViewer({
                                                documentId: rel.document_id as number,
                                                articles: [],
                                                query: m.question || '',
                                              })
                                            }
                                            className="shrink-0 px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-blue-50 text-blue-700 font-medium text-[11px] transition"
                                          >
                                            Xem văn bản
                                          </button>
                                        )}
                                      </div>
                                    ))}
                                  </div>
                                )}
                              </div>
                            )
                          })()}
                        </div>
                      </div>
                    )}
                  </div>
                ))}
                <div ref={bottomRef} />
              </div>
            )}
          </div>
        </main>

        {/* Pinned Bottom Composer */}
        <footer className="shrink-0 bg-white border-t border-slate-200 px-4 sm:px-8 pt-3 pb-2.5">
          <form
            onSubmit={(e) => {
              e.preventDefault()
              sendQuestion(input)
            }}
            className="max-w-6xl mx-auto flex items-center gap-2 rounded-2xl border border-slate-300 bg-white p-2 pl-4 shadow-sm focus-within:border-blue-500 focus-within:ring-2 focus-within:ring-blue-500/20 transition"
          >
            <input
              ref={inputRef}
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Nhập câu hỏi pháp luật (vd: Bị đuổi việc không báo trước thì xử lý sao?)..."
              className="flex-1 py-2 text-[15.5px] bg-transparent text-slate-900 placeholder:text-slate-400 focus:outline-none"
              disabled={loading}
            />
            <button
              type="submit"
              disabled={loading || !input.trim()}
              className="px-5 py-2.5 rounded-xl bg-blue-600 text-white font-medium text-[15px] hover:bg-blue-700 disabled:opacity-50 inline-flex items-center gap-1.5 transition shadow-sm shrink-0"
            >
              <Send className="w-4 h-4" />
              Gửi
            </button>
          </form>
          <p className="max-w-5xl mx-auto mt-1.5 text-center text-xs text-slate-400 flex items-center justify-center gap-1">
            <AlertTriangle className="w-3 h-3 text-amber-500 shrink-0" />
            Thông tin chỉ mang tính tham khảo, không thay thế tư vấn pháp lý chuyên nghiệp.
          </p>
        </footer>
      </div>

      {/* Multi-page Official National Assembly Document Viewer */}
      {viewer && (
        <LegalDocumentViewerModal
          documentId={viewer.documentId}
          articles={viewer.articles}
          initialArticle={viewer.initialArticle}
          query={viewer.query}
          onClose={() => setViewer(null)}
        />
      )}
    </div>
  )
}
