import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ExternalLink,
  FileSearch,
  Landmark,
  LogOut,
  MessageSquare,
  Plus,
  Scale,
  Send,
  Settings,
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
import { Citation } from '../api/client'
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

interface ChatMsg {
  id: string
  role: 'user' | 'assistant'
  text: string
  question?: string
  citations?: Citation[]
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

function escapeRegExp(s: string) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

// Highlight các con số pháp lý quan trọng & từ khóa khớp câu hỏi trong văn bản trả lời
const KEY_FACT_SOURCE =
  '\\b\\d+(?:[.,]\\d+)?\\s*(?:%|phần trăm|ngày làm việc|ngày|tháng|năm|giờ|tuổi|điểm|triệu đồng|tỷ đồng|đồng|thành viên|cổ đông)\\b|\\bĐiều\\s+\\d+[a-z]?\\b|\\bKhoản\\s+\\d+\\b'
const KEY_FACT_PATTERN = new RegExp(`(${KEY_FACT_SOURCE})`, 'gi')

function RenderRichInline({ text, highlightTerms = [] }: { text: string; highlightTerms?: string[] }) {
  // Tách **bold** trước
  const boldParts = text.split(/(\*\*[^*]+\*\*)/g)
  return (
    <>
      {boldParts.map((part, idx) => {
        if (part.startsWith('**') && part.endsWith('**')) {
          return (
            <strong key={idx} className="font-semibold text-slate-950">
              {part.slice(2, -2)}
            </strong>
          )
        }
        // Highlight số liệu pháp lý & từ khóa quan trọng (chỉ 1 capture group duy nhất để split không lặp chữ)
        const extra = highlightTerms.filter((t) => t.length >= 4).slice(0, 4)
        const combinedRegex = extra.length
          ? new RegExp(`(${KEY_FACT_SOURCE}|${extra.map(escapeRegExp).join('|')})`, 'gi')
          : KEY_FACT_PATTERN
        const segments = part.split(combinedRegex)
        return (
          <span key={idx}>
            {segments.map((seg, si) => {
              if (!seg) return null
              if (si % 2 === 1) {
                const isNumberFact = /\d/.test(seg) || /^điều\s|^khoản\s/i.test(seg)
                return (
                  <mark
                    key={si}
                    className={
                      isNumberFact
                        ? 'bg-amber-200/90 text-amber-950 font-semibold px-1 py-0.5 rounded'
                        : 'bg-blue-100/80 text-blue-950 px-0.5 rounded'
                    }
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

function FormattedAnswer({ text, matchTerms = [] }: { text: string; matchTerms?: string[] }) {
  const lines = text.split('\n')
  return (
    <div className="space-y-2 text-[14.5px] leading-relaxed text-slate-800">
      {lines.map((raw, i) => {
        const line = raw.trim()
        if (!line) return <div key={i} className="h-1" />

        if (line.startsWith('### ')) {
          return (
            <div
              key={i}
              className="flex items-center gap-2 pt-2 pb-1 text-sm font-bold text-blue-900 border-b border-blue-100"
            >
              <CheckCircle2 className="w-4 h-4 text-blue-600 shrink-0" />
              <span>{line.slice(4)}</span>
            </div>
          )
        }

        if (line.startsWith('- ') || line.startsWith('* ')) {
          return (
            <div key={i} className="flex items-start gap-2.5 pl-1">
              <span className="w-1.5 h-1.5 rounded-full bg-blue-600 mt-2 shrink-0" />
              <div className="flex-1">
                <RenderRichInline text={line.slice(2)} highlightTerms={matchTerms} />
              </div>
            </div>
          )
        }

        if (line.startsWith('> ')) {
          return (
            <div
              key={i}
              className="mt-2 px-3 py-2 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-900"
            >
              {line.slice(2)}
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
  const [viewer, setViewer] = useState<ViewerState | null>(null)
  const bottomRef = useRef<HTMLDivElement>(null)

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
    <div className="min-h-screen flex flex-col bg-gradient-to-b from-slate-50 to-slate-100">
      {/* Header */}
      <header className="bg-white/95 backdrop-blur border-b border-slate-200 px-6 py-3.5 flex items-center justify-between sticky top-0 z-20 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-blue-700 to-indigo-800 flex items-center justify-center shadow">
            <Scale className="w-5 h-5 text-white" />
          </div>
          <div>
            <h1 className="font-bold text-slate-900 text-lg leading-tight">
              LegalVN — Trợ lý Tra cứu Pháp luật Việt Nam
            </h1>
            <p className="text-xs text-slate-500">
              {info?.has_data
                ? `${info.total_documents} văn bản • ${info.total_chunks} đoạn luật • Trích dẫn & Highlight trực tiếp trên văn bản Quốc hội`
                : 'Chưa có dữ liệu pháp luật được lập chỉ mục'}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          {authReady && (
            user ? (
              <div className="flex items-center gap-2.5 bg-slate-50 border border-slate-200 rounded-lg px-2.5 py-1.5">
                {user.avatar_url ? (
                  <img
                    src={user.avatar_url}
                    alt={user.name}
                    className="w-6 h-6 rounded-full object-cover"
                    referrerPolicy="no-referrer"
                  />
                ) : (
                  <div className="w-6 h-6 rounded-full bg-blue-600 text-white text-xs font-bold flex items-center justify-center">
                    {(user.name || user.email).charAt(0).toUpperCase()}
                  </div>
                )}
                <span className="text-xs font-medium text-slate-700 hidden sm:inline max-w-[140px] truncate">
                  {user.name || user.email}
                </span>
                <button
                  onClick={handleLogout}
                  title="Đăng xuất"
                  className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-red-600 transition px-1.5 py-0.5 rounded hover:bg-red-50"
                >
                  <LogOut className="w-3.5 h-3.5" />
                  <span className="hidden md:inline">Đăng xuất</span>
                </button>
              </div>
            ) : (
              <button
                onClick={startGoogleLogin}
                className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg bg-white border border-slate-300 text-slate-800 text-sm font-medium hover:bg-slate-50 hover:border-slate-400 transition shadow-sm"
              >
                <GoogleIcon />
                Đăng nhập với Google
              </button>
            )
          )}
          <Link
            to="/admin"
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg bg-slate-900 text-white text-sm font-medium hover:bg-slate-800 transition"
          >
            <Settings className="w-4 h-4" />
            Trang Quản trị
          </Link>
        </div>
      </header>

      {/* Disclaimer */}
      <div className="bg-amber-50 border-b border-amber-200 px-6 py-2 text-xs text-amber-900 flex items-center gap-2 justify-center">
        <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
        <span>
          <strong>Lưu ý:</strong> Thông tin chỉ mang tính tham khảo, không thay thế tư vấn pháp lý chuyên nghiệp.
        </span>
      </div>

      {/* Filters bar */}
      <div className="bg-white border-b border-slate-200 px-6 py-2.5 flex flex-wrap items-center gap-3 justify-center">
        <select
          value={selectedDomain}
          onChange={(e) => setSelectedDomain(e.target.value)}
          className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm bg-white"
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
          className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm bg-white max-w-sm"
        >
          <option value="">Tất cả văn bản luật</option>
          {(info?.documents || []).map((doc) => (
            <option key={doc.id} value={doc.id}>
              {doc.ten} {doc.so_hieu ? `(${doc.so_hieu})` : ''}
            </option>
          ))}
        </select>
      </div>

      {/* Main Workspace: Sidebar Lịch sử trò chuyện + Chat Area */}
      <div className="flex-1 flex max-w-7xl w-full mx-auto">
        {/* Sidebar lưu phiên trò chuyện */}
        <aside className="hidden md:flex w-64 shrink-0 flex-col border-r border-slate-200 bg-white/80 p-3 gap-2">
          <button
            onClick={handleNewChat}
            className="w-full inline-flex items-center justify-center gap-2 px-3 py-2 rounded-lg bg-blue-600 text-white text-sm font-medium hover:bg-blue-700 transition shadow-sm"
          >
            <Plus className="w-4 h-4" />
            Cuộc trò chuyện mới
          </button>

          {user ? (
            <div className="flex-1 overflow-y-auto space-y-1 mt-1">
              <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-400 px-2 py-1">
                Lịch sử đã lưu ({sessions.length})
              </div>
              {sessions.length === 0 ? (
                <p className="text-xs text-slate-500 px-2 py-2">
                  Chưa có phiên trò chuyện nào. Hãy đặt câu hỏi để tự động lưu.
                </p>
              ) : (
                sessions.map((s) => (
                  <div
                    key={s.id}
                    onClick={() => handleSelectSession(s.id)}
                    className={`group flex items-center justify-between gap-2 px-2.5 py-2 rounded-lg cursor-pointer text-xs transition ${
                      activeSessionId === s.id
                        ? 'bg-blue-50 text-blue-900 font-semibold border border-blue-200'
                        : 'text-slate-700 hover:bg-slate-100'
                    }`}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <MessageSquare className="w-3.5 h-3.5 shrink-0 text-slate-400" />
                      <span className="truncate">{s.title}</span>
                    </div>
                    <button
                      onClick={(e) => handleDeleteSession(s.id, e)}
                      title="Xóa cuộc trò chuyện"
                      className="opacity-0 group-hover:opacity-100 text-slate-400 hover:text-red-600 p-1 rounded transition"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))
              )}
            </div>
          ) : (
            <div className="mt-2 p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-600 space-y-2.5">
              <p className="leading-relaxed">
                Đăng nhập bằng tài khoản <strong>Google</strong> để tự động lưu và xem lại các phiên trò chuyện của bạn.
              </p>
              <button
                onClick={startGoogleLogin}
                className="w-full inline-flex items-center justify-center gap-2 px-3 py-2 rounded-lg bg-white border border-slate-300 text-slate-800 font-medium hover:bg-slate-100 transition"
              >
                <GoogleIcon />
                Đăng nhập với Google
              </button>
            </div>
          )}
        </aside>

        {/* Chat Area */}
        <div className="flex-1 max-w-4xl w-full mx-auto px-4 py-6 flex flex-col">
        {info && !info.has_data && (
          <div className="bg-white border border-blue-200 rounded-xl p-6 text-center shadow-sm mb-6">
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

        {messages.length === 0 && (
          <div className="my-auto py-8">
            <div className="text-center mb-6">
              <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-blue-100 text-blue-700 text-xs font-semibold mb-2">
                <Sparkles className="w-3.5 h-3.5" /> Trả lời nổi bật trọng tâm • Highlight đa trang trên văn bản Quốc hội
              </div>
              <h2 className="text-xl font-bold text-slate-900">Bạn muốn tra cứu quy định pháp luật nào?</h2>
            </div>

            <div className="grid sm:grid-cols-2 gap-2.5">
              {(info?.sample_questions || []).slice(0, 8).map((sq, idx) => (
                <button
                  key={idx}
                  onClick={() => sendQuestion(sq)}
                  className="text-left p-3.5 rounded-xl bg-white border border-slate-200 hover:border-blue-400 hover:shadow-md text-sm text-slate-700 transition"
                >
                  {sq}
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="space-y-6">
          {messages.map((m) => (
            <div
              key={m.id}
              className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}
            >
              {m.role === 'user' ? (
                <div className="max-w-[82%] rounded-2xl rounded-br-sm px-4 py-3 text-sm bg-gradient-to-r from-blue-600 to-indigo-600 text-white shadow-sm leading-relaxed">
                  {m.text}
                </div>
              ) : (
                <div className="w-full max-w-[95%] bg-white border border-slate-200 rounded-2xl shadow-md overflow-hidden">
                  {/* Assistant Card Header */}
                  <div className="px-5 py-3 bg-gradient-to-r from-slate-900 to-blue-950 text-white flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs font-semibold">
                      <Scale className="w-4 h-4 text-amber-300" />
                      <span>Kết quả tra cứu pháp lý</span>
                    </div>
                    <span className="text-[11px] px-2.5 py-0.5 rounded-full bg-white/15 text-blue-100">
                      {m.mode === 'claude' ? 'Claude RAG' : 'Trích xuất căn cứ trực tiếp'}
                    </span>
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
                    {m.text ? (
                      <FormattedAnswer text={m.text} matchTerms={m.matchTerms} />
                    ) : (
                      <div className="text-sm text-slate-400 animate-pulse">
                        Đang tra cứu căn cứ pháp lý trong văn bản Quốc hội...
                      </div>
                    )}

                    {/* Official National Assembly Source Cards */}
                    {m.citations && m.citations.length > 0 && (
                      <div className="mt-5 pt-4 border-t border-slate-200">
                        <div className="flex items-center justify-between mb-3">
                          <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-slate-700">
                            <Landmark className="w-4 h-4 text-red-700" />
                            Nguồn văn bản do Quốc hội ban hành ({m.citations.length})
                          </div>
                          <span className="text-[11px] text-slate-400">
                            Ấn để mở file văn bản & highlight đa trang
                          </span>
                        </div>

                        <div className="grid sm:grid-cols-2 gap-3">
                          {m.citations.map((c, i) => (
                            <div
                              key={c.chunk_id}
                              className="group rounded-xl border border-slate-200 hover:border-amber-400 bg-slate-50/70 hover:bg-amber-50/40 p-3.5 transition flex flex-col justify-between gap-2.5"
                            >
                              <div>
                                <div className="flex items-center justify-between gap-2">
                                  <span className="inline-flex items-center gap-1 text-[10px] font-bold uppercase px-2 py-0.5 rounded bg-red-100 text-red-800">
                                    [{i + 1}] Quốc hội
                                  </span>
                                  {c.so_hieu && (
                                    <span className="text-[11px] font-mono text-slate-500">{c.so_hieu}</span>
                                  )}
                                </div>
                                <div className="font-bold text-xs text-slate-900 mt-1.5">
                                  {c.citation}
                                </div>
                                <p className="text-xs text-slate-600 mt-1 line-clamp-2 leading-relaxed">
                                  {c.key_excerpt || c.snippet}
                                </p>
                              </div>

                              <div className="flex items-center justify-between pt-2 border-t border-slate-200/70 gap-2">
                                <button
                                  onClick={() => openOfficialDocument(m, c)}
                                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-600 text-slate-950 font-semibold text-xs transition shadow-sm"
                                >
                                  <FileSearch className="w-3.5 h-3.5" />
                                  Mở file & Highlight
                                </button>
                                <a
                                  href={c.url}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="inline-flex items-center gap-1 text-[11px] text-blue-600 hover:underline"
                                >
                                  vbpl.vn <ExternalLink className="w-3 h-3" />
                                </a>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          ))}
          <div ref={bottomRef} />
        </div>
      </div>

      {/* Input Form */}
      <div className="bg-white border-t border-slate-200 p-4 sticky bottom-0 shadow-[0_-2px_10px_rgba(0,0,0,0.03)]">
        <form
          onSubmit={(e) => {
            e.preventDefault()
            sendQuestion(input)
          }}
          className="max-w-4xl mx-auto flex gap-2"
        >
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Nhập câu hỏi pháp luật (vd: Thời gian thử việc tối đa là bao lâu?)..."
            className="flex-1 border border-slate-300 rounded-xl px-4 py-3 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            disabled={loading}
          />
          <button
            type="submit"
            disabled={loading || !input.trim()}
            className="px-5 py-3 rounded-xl bg-blue-600 text-white font-medium text-sm hover:bg-blue-700 disabled:opacity-50 inline-flex items-center gap-2 transition shadow-sm"
          >
            <Send className="w-4 h-4" />
            Gửi
          </button>
        </form>
        </div>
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
