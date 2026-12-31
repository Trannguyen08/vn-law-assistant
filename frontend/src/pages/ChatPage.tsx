import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  AlertTriangle,
  ArrowRight,
  BookOpen,
  Calculator,
  Calendar,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Copy,
  ExternalLink,
  FileDiff,
  FileSearch,
  FileSignature,
  GitBranch,
  HelpCircle,
  Landmark,
  ListChecks,
  Lock,
  LogOut,
  MessageSquare,
  Newspaper,
  PanelLeft,
  Plus,
  Scale,
  Send,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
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
import ConfirmDialog from '../components/ConfirmDialog'
import FileAnalyzeButton from '../components/FileAnalyzeButton'
import LegalDocumentViewerModal, { prefetchOfficialPdfInfo } from '../components/LegalDocumentViewerModal'
import LegalFormModal from '../components/LegalFormModal'
import PublicTopBar from '../components/PublicTopBar'
import VoiceInputButton from '../components/VoiceInputButton'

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
  piiRedactedTypes?: string[]
  keyBadges?: string[]
  matchTerms?: string[]
  mode?: string
  isPending?: boolean
}

const LIFE_SCENARIO_GROUPS = [
  {
    title: 'Đi làm & Lương thưởng',
    questions: [
      'Bị đuổi việc không báo trước thì xử lý sao?',
      'Lương gross 30 triệu/tháng, có 1 người phụ thuộc, tính thuế TNCN?',
    ],
  },
  {
    title: 'Giao thông đường bộ',
    questions: [
      'Chạy xe vượt đèn đỏ bị phạt bao nhiêu tiền theo Nghị định 168?',
      'Mức phạt vi phạm nồng độ cồn đối với xe máy và ô tô hiện nay?',
    ],
  },
  {
    title: 'Nhà đất & Hôn nhân',
    questions: [
      'Chủ nhà tự ý đuổi người thuê trước hạn hợp đồng có được không?',
      'Ly hôn thì con nhỏ ai được quyền nuôi và chia tài sản thế nào?',
    ],
  },
  {
    title: 'Kinh doanh & Tình huống đời sống',
    questions: [
      'Kinh doanh mà không đóng thuế có bị sao không?',
      'Tình huống vô tình gây thương tích khi tự vệ được xử lý ra sao?',
    ],
  },
]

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

// 1) Trích dẫn điều khoản trong ngoặc hoặc đứng trực tiếp -> TÔ MÀU XANH DƯƠNG nổi bật
const LEGAL_CITE_INLINE_SOURCE =
  '\\([^()\\n]*(?:Điều\\s+\\d+|Khoản\\s+\\d+|Nghị\\s+định\\s+\\d+|Bộ\\s+luật|Luật\\s+[A-ZĐÀ-Ỹ]|Thông\\s+tư\\s+\\d+)[^()\\n]*\\)|' +
  '\\b(?:Khoản\\s+\\d+[a-z]?(?:,\\s*\\d+[a-z]?)*(?:\\s+và\\s+\\d+[a-z]?)?\\s+)?Điều\\s+\\d+[a-z]?(?:\\s*,\\s*Khoản\\s+\\d+[a-z]?(?:,\\s*\\d+[a-z]?)*)?\\b|' +
  '\\bKhoản\\s+\\d+[a-z]?\\b|' +
  '\\b\\d+\\/\\d{4}\\/(?:QH\\d+|NĐ-CP|ND-CP|TT-[A-ZĐ]+|UBTVQH\\d+)\\b'

// 2) Số liệu pháp lý quan trọng (mức phạt, số lần, thời hạn, tiền, tỷ lệ %) -> TÔ MÀU NỔI BẬT (vàng/đỏ-nâu)
const KEY_NUMBER_SOURCE =
  '\\b\\d+(?:[.,]\\d+)?(?:\\s*(?:đến|-|–)\\s*\\d+(?:[.,]\\d+)?)?\\s*(?:%|phần\\s+trăm|lần|ngày\\s+làm\\s+việc|ngày|tháng\\s+lương|tháng\\s+tiền\\s+lương|tháng|năm|giờ|tuổi|điểm|triệu\\s+đồng|tỷ\\s+đồng|triệu|tỷ|đồng|VNĐ|thành\\s+viên|cổ\\s+đông)\\b'

const INLINE_HIGHLIGHT_RE = new RegExp(`(${LEGAL_CITE_INLINE_SOURCE})|(${KEY_NUMBER_SOURCE})`, 'gi')

function renderHighlightedSpan(rawText: string, keyPrefix: string, isBold = false) {
  const nodes: React.ReactNode[] = []
  let lastIdx = 0
  const re = new RegExp(INLINE_HIGHLIGHT_RE.source, 'gi')
  let match: RegExpExecArray | null
  let idx = 0

  while ((match = re.exec(rawText)) !== null) {
    if (match.index > lastIdx) {
      const plain = rawText.slice(lastIdx, match.index)
      nodes.push(
        isBold ? (
          <strong key={`${keyPrefix}_p_${idx}`} className="font-semibold text-slate-950">
            {plain}
          </strong>
        ) : (
          <span key={`${keyPrefix}_p_${idx}`}>{plain}</span>
        ),
      )
    }
    if (match[1]) {
      // Điều khoản pháp lý -> màu xanh dương sắc nét
      nodes.push(
        <span
          key={`${keyPrefix}_c_${idx}`}
          className="inline text-blue-700 font-semibold bg-blue-50/90 px-1.5 py-0.5 rounded"
        >
          {match[1]}
        </span>,
      )
    } else if (match[2]) {
      // Số liệu quan trọng -> màu nổi bật (nền vàng nhạt, chữ đỏ đậm)
      nodes.push(
        <mark
          key={`${keyPrefix}_n_${idx}`}
          className="bg-amber-100 text-red-800 font-bold px-1.5 py-0.5 rounded"
        >
          {match[2]}
        </mark>,
      )
    }
    lastIdx = re.lastIndex
    idx += 1
  }

  if (lastIdx < rawText.length) {
    const rest = rawText.slice(lastIdx)
    nodes.push(
      isBold ? (
        <strong key={`${keyPrefix}_end`} className="font-semibold text-slate-950">
          {rest}
        </strong>
      ) : (
        <span key={`${keyPrefix}_end`}>{rest}</span>
      ),
    )
  }

  return nodes
}

function RenderRichInline({ text }: { text: string; highlightTerms?: string[] }) {
  // Hỗ trợ **bold**, *italic* và `code` gọn gàng (không lộ ký tự backtick thô)
  const tokens = text.split(/(\*\*[^*]+\*\*|\*[^*\n]+\*|`[^`\n]+`)/g)
  return (
    <>
      {tokens.map((part, idx) => {
        if (!part) return null
        if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
          return <span key={idx}>{renderHighlightedSpan(part.slice(2, -2), `b_${idx}`, true)}</span>
        }
        if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
          return (
            <span
              key={idx}
              className="font-mono font-semibold text-slate-900 bg-slate-100 px-1.5 py-0.5 rounded text-[0.92em]"
            >
              {part.slice(1, -1)}
            </span>
          )
        }
        if (part.startsWith('*') && part.endsWith('*') && part.length > 2) {
          const inner = part.slice(1, -1)
          const isLegalCite = /(?:Điều\s+\d+|Khoản\s+\d+|Nghị\s+định|Bộ\s+luật|Luật\s+)/i.test(inner)
          if (isLegalCite) {
            return (
              <span
                key={idx}
                className="inline text-blue-700 font-semibold bg-blue-50/90 px-1.5 py-0.5 rounded"
              >
                {inner}
              </span>
            )
          }
          return (
            <em key={idx} className="italic text-slate-700">
              {renderHighlightedSpan(inner, `i_${idx}`, false)}
            </em>
          )
        }
        return <span key={idx}>{renderHighlightedSpan(part, `t_${idx}`, false)}</span>
      })}
    </>
  )
}

interface ParsedAnswer {
  warnings: string[]
  summary: string[]
  details: string[]
  practicalNotes: string[]
  nextSteps: string[]
  clarifying: string[]
  followups: string[]
  disclaimer: string
}

function parseStructuredAnswer(text: string): ParsedAnswer {
  const result: ParsedAnswer = {
    warnings: [],
    summary: [],
    details: [],
    practicalNotes: [],
    nextSteps: [],
    clarifying: [],
    followups: [],
    disclaimer: '',
  }
  const lines = text.split('\n')
  let section: 'none' | 'summary' | 'details' | 'practicalNotes' | 'nextSteps' | 'clarifying' | 'followups' = 'none'
  let inFence = false

  for (const raw of lines) {
    const line = raw.trim()

    if (line.startsWith('```')) {
      inFence = !inFence
      if (section === 'summary') {
        result.details.push(line)
      } else {
        result.details.push(line)
      }
      continue
    }

    if (inFence) {
      if (line) {
        result.details.push(line)
      }
      continue
    }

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
      } else if (heading.includes('lưu ý thực tế') || heading.includes('lưu ý quan trọng')) {
        section = 'practicalNotes'
      } else if (heading.includes('bước tiếp theo') || heading.includes('hành động') || heading.includes('nên làm')) {
        section = 'nextSteps'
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
    } else if (section === 'practicalNotes') {
      if (cleanBullet) result.practicalNotes.push(cleanBullet)
    } else if (section === 'nextSteps') {
      if (cleanBullet) result.nextSteps.push(cleanBullet)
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

type RichBlock =
  | { kind: 'table'; headers: string[]; rows: string[][] }
  | { kind: 'flow'; title: string; steps: { label: string; detail: string }[] }
  | { kind: 'lines'; lines: string[] }

function parseTableRowCells(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '')
  return trimmed.split('|').map((c) => c.trim())
}

function isTableSeparatorLine(line: string): boolean {
  return /^\|?(\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?$/.test(line.trim())
}

function parseFlowBlock(rawLines: string[]): { title: string; steps: { label: string; detail: string }[] } {
  const cleaned = rawLines
    .map((l) => l.trim())
    .filter((l) => l && !/^(?:flowchart|graph)\s+(?:TD|LR|TB|RL)/i.test(l))

  let title = 'Sơ đồ quy trình'
  const stepLines: string[] = []
  cleaned.forEach((ln, idx) => {
    const hasSep = ln.includes('|') || ln.includes('-->') || ln.includes('->')
    if (idx === 0 && !hasSep && !/^bước\s+\d+/i.test(ln)) {
      title = ln.replace(/^#+\s*/, '').replace(/\*\*/g, '')
    } else {
      stepLines.push(ln)
    }
  })

  const steps: { label: string; detail: string }[] = []
  for (const sl of stepLines) {
    if (sl.includes('|')) {
      const [left, ...rest] = sl.split('|')
      steps.push({ label: left.trim(), detail: rest.join('|').trim() })
    } else if (sl.includes('-->') || sl.includes('->')) {
      const arrowParts = sl.split(/--+>|->/).map((p) =>
        p
          .replace(/^[A-Za-z0-9_]+\s*\["?/, '')
          .replace(/"?\]$/, '')
          .trim(),
      )
      for (const ap of arrowParts) {
        if (ap && !steps.some((s) => s.label === ap)) {
          steps.push({ label: ap, detail: '' })
        }
      }
    } else {
      steps.push({ label: sl, detail: '' })
    }
  }
  return { title, steps }
}

function parseRichBlocks(lines: string[]): RichBlock[] {
  const blocks: RichBlock[] = []
  let textBuf: string[] = []
  let i = 0

  const flushText = () => {
    if (textBuf.length > 0) {
      blocks.push({ kind: 'lines', lines: textBuf })
      textBuf = []
    }
  }

  while (i < lines.length) {
    const cur = lines[i].trim()

    // 1. Fenced flowchart / diagram block
    if (/^```(?:flow|diagram|mermaid)/i.test(cur)) {
      flushText()
      i += 1
      const flowLines: string[] = []
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        flowLines.push(lines[i])
        i += 1
      }
      if (i < lines.length && lines[i].trim().startsWith('```')) i += 1
      const parsedFlow = parseFlowBlock(flowLines)
      if (parsedFlow.steps.length > 0) {
        blocks.push({ kind: 'flow', ...parsedFlow })
      }
      continue
    }

    // Ignore unknown opening/closing fence markers gracefully
    if (cur.startsWith('```')) {
      i += 1
      continue
    }

    // 2. Markdown table block
    if (cur.startsWith('|') && cur.includes('|', 1)) {
      const tblLines: string[] = []
      let j = i
      while (j < lines.length && lines[j].trim().startsWith('|')) {
        tblLines.push(lines[j].trim())
        j += 1
      }
      if (tblLines.length >= 2) {
        flushText()
        const nonSep = tblLines.filter((tl) => !isTableSeparatorLine(tl))
        const headers = parseTableRowCells(nonSep[0] || tblLines[0])
        const rows = nonSep.slice(1).map(parseTableRowCells)
        blocks.push({ kind: 'table', headers, rows })
        i = j
        continue
      }
    }

    textBuf.push(lines[i])
    i += 1
  }

  flushText()
  return blocks
}

function FormattedAnswer({
  text,
  matchTerms = [],
  clarifyingQuestions = [],
  questionText = '',
  disabled = false,
  onSelectFollowup,
  onSelectClarifying,
}: {
  text: string
  matchTerms?: string[]
  clarifyingQuestions?: ClarifyingItem[]
  questionText?: string
  disabled?: boolean
  onSelectFollowup?: (q: string) => void
  onSelectClarifying?: (prompt: string) => void
}) {
  const parsed = parseStructuredAnswer(text)
  const hasStructured =
    parsed.summary.length > 0 || parsed.clarifying.length > 0 || parsed.followups.length > 0

  const renderTextLines = (lines: string[], keyOffset = 0) => {
    let inSubGroup = false
    return (
      <div className="space-y-2 text-[15.5px] leading-[1.7] text-slate-800">
        {lines.map((line, i) => {
          const stripped = line.replace(/^\*\*|\*\*$/g, '').trim()
          // 1) Tiêu đề mục đánh số lớn (vd: "1. Đối với thuế nội địa...:") -> KHÔNG có dấu list, nổi bật tách nhóm rõ ràng
          if (/^\d+\.\s+/.test(stripped) && (stripped.endsWith(':') || line.startsWith('**'))) {
            inSubGroup = false
            return (
              <div
                key={`${keyOffset}-${i}`}
                className="pt-2.5 pb-1 font-bold text-[15.5px] text-slate-900 border-b border-slate-100"
              >
                <RenderRichInline text={line} highlightTerms={matchTerms} />
              </div>
            )
          }

          if (line.startsWith('- ') || line.startsWith('* ')) {
            const content = line.slice(2).trim()
            const plainContent = content.replace(/\*\*/g, '').trim()
            // 2) Dòng tiêu đề phụ kết thúc bằng dấu ':' (vd: "- **Mức phạt tiền:**") -> KHÔNG vẽ dấu chấm list!
            const isSubHeadingOnly = plainContent.endsWith(':') && plainContent.length <= 65
            if (isSubHeadingOnly) {
              inSubGroup = true
              return (
                <div key={`${keyOffset}-${i}`} className="pl-4 pt-1.5 font-semibold text-[15px] text-slate-900">
                  <RenderRichInline text={content} highlightTerms={matchTerms} />
                </div>
              )
            }
            // 3) Mục list thật sự -> thụt lề rõ ràng so với text thường (pl-5 hoặc pl-9 nếu dưới sub-heading)
            return (
              <div
                key={`${keyOffset}-${i}`}
                className={`flex items-start gap-2.5 ${inSubGroup ? 'pl-9' : 'pl-5'}`}
              >
                <span className="w-1.5 h-1.5 rounded-full bg-blue-600 mt-2.5 shrink-0" />
                <div className="flex-1">
                  <RenderRichInline text={content} highlightTerms={matchTerms} />
                </div>
              </div>
            )
          }

          inSubGroup = false
          return (
            <p key={`${keyOffset}-${i}`} className="text-slate-800">
              <RenderRichInline text={line} highlightTerms={matchTerms} />
            </p>
          )
        })}
      </div>
    )
  }

  const renderLines = (lines: string[]) => {
    const blocks = parseRichBlocks(lines)
    return (
      <div className="space-y-3.5">
        {blocks.map((blk, bIdx) => {
          if (blk.kind === 'table') {
            return (
              <div
                key={`tbl-${bIdx}`}
                className="my-2 overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm"
              >
                <table className="w-full text-left border-collapse text-[13.5px]">
                  <thead>
                    <tr className="bg-slate-100/95 border-b border-slate-200 text-slate-900">
                      {blk.headers.map((h, hIdx) => (
                        <th key={hIdx} className="px-3.5 py-2.5 font-bold whitespace-nowrap">
                          <RenderRichInline text={h} highlightTerms={matchTerms} />
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {blk.rows.map((row, rIdx) => (
                      <tr key={rIdx} className="hover:bg-blue-50/35 transition-colors">
                        {blk.headers.map((_, cIdx) => (
                          <td key={cIdx} className="px-3.5 py-2.5 text-slate-800 align-top">
                            <RenderRichInline text={row[cIdx] || ''} highlightTerms={matchTerms} />
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          }

          if (blk.kind === 'flow') {
            return (
              <div
                key={`flow-${bIdx}`}
                className="my-2 rounded-xl border border-blue-200/80 bg-gradient-to-br from-slate-50 via-blue-50/40 to-indigo-50/30 p-4 shadow-sm"
              >
                <div className="flex items-center gap-2 text-[12.5px] font-bold uppercase tracking-wide text-blue-900 mb-3">
                  <GitBranch className="w-4 h-4 text-blue-600 shrink-0" />
                  <span>{blk.title}</span>
                </div>
                <div className="flex flex-col sm:flex-row sm:flex-wrap items-stretch sm:items-center gap-2">
                  {blk.steps.map((st, sIdx) => (
                    <div key={sIdx} className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
                      <div className="rounded-xl bg-white border border-slate-200/90 px-3.5 py-2.5 shadow-sm min-w-[175px] max-w-[260px]">
                        <div className="flex items-center gap-2">
                          <span className="inline-flex items-center justify-center w-5 h-5 rounded-full bg-blue-600 text-white text-[11px] font-bold shrink-0">
                            {sIdx + 1}
                          </span>
                          <span className="font-bold text-[13px] text-slate-900 leading-snug">
                            <RenderRichInline text={st.label.replace(/^Bước\s+\d+:\s*/i, '')} />
                          </span>
                        </div>
                        {st.detail && (
                          <p className="text-[12.5px] text-slate-600 mt-1.5 leading-relaxed">
                            <RenderRichInline text={st.detail} highlightTerms={matchTerms} />
                          </p>
                        )}
                      </div>
                      {sIdx < blk.steps.length - 1 && (
                        <ArrowRight className="w-4 h-4 text-blue-500 shrink-0 self-center rotate-90 sm:rotate-0" />
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )
          }

          return <div key={`lines-${bIdx}`}>{renderTextLines(blk.lines, bIdx)}</div>
        })}
      </div>
    )
  }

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

      {/* 2a. Lưu ý thực tế (áp dụng cho mọi lĩnh vực khi hữu ích) */}
      {parsed.practicalNotes.length > 0 && (
        <div className="rounded-xl bg-amber-50/70 border border-amber-200/90 border-l-4 border-l-amber-500 px-4 py-3.5">
          <div className="flex items-center gap-2 text-[13px] font-bold uppercase tracking-wide text-amber-950 mb-2">
            <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
            Lưu ý thực tế
          </div>
          <div className="space-y-1.5 text-[14.5px] leading-relaxed text-slate-800">
            {parsed.practicalNotes.map((note, idx) => (
              <div key={idx} className="flex items-start gap-2.5 pl-2">
                <span className="w-1.5 h-1.5 rounded-full bg-amber-600 mt-2.5 shrink-0" />
                <div className="flex-1">
                  <RenderRichInline text={note} />
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 2b. Tầng 3 (Plan 5): Các bước hành động thực tế nên làm tiếp theo */}
      {parsed.nextSteps.length > 0 && (
        <div className="rounded-xl bg-slate-50 border border-slate-200 px-4 py-3.5">
          <div className="flex items-center gap-2 text-[13px] font-bold uppercase tracking-wide text-slate-800 mb-2">
            <ListChecks className="w-4 h-4 text-blue-700 shrink-0" />
            Bước tiếp theo nên làm
          </div>
          <div className="space-y-1.5 text-[14.5px] leading-relaxed text-slate-800">
            {parsed.nextSteps.map((step, idx) => (
              <div key={idx} className="flex items-start gap-2">
                <span className="inline-flex items-center justify-center w-5 h-5 rounded-full bg-blue-700 text-white text-[11px] font-bold shrink-0 mt-0.5">
                  {idx + 1}
                </span>
                <div className="flex-1">
                  <RenderRichInline text={step} />
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 3. KHUNG LÀM RÕ TÌNH HUỐNG HỢP NHẤT (chỉ 1 khung duy nhất, gọn gàng, bấm chọn trực tiếp!) */}
      {(clarifyingQuestions.length > 0 || parsed.clarifying.length > 0) && (
        <div className="rounded-xl bg-blue-50/50 border border-blue-200/80 px-4 py-3.5 space-y-3">
          <div className="flex items-center gap-2 text-[13px] font-bold uppercase tracking-wide text-blue-900">
            <HelpCircle className="w-4 h-4 text-blue-600 shrink-0" />
            Thu hẹp đúng trường hợp của bạn
          </div>

          {clarifyingQuestions.length > 0 ? (
            <div className="space-y-2.5">
              {clarifyingQuestions.map((cq, qi) => (
                <div key={qi} className="space-y-1.5">
                  <div className="text-[14px] font-medium text-slate-800">{cq.question}</div>
                  <div className="flex flex-wrap gap-2">
                    {cq.quick_options.map((opt, oi) => (
                      <button
                        key={oi}
                        type="button"
                        disabled={disabled}
                        onClick={() => onSelectFollowup?.(`${questionText} — ${opt}`)}
                        className="px-3 py-1.5 rounded-lg bg-white hover:bg-blue-700 hover:text-white border border-blue-200 hover:border-blue-700 text-[13px] font-semibold text-slate-800 transition shadow-sm"
                      >
                        {opt}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="flex flex-wrap gap-2">
              {parsed.clarifying.map((cq, idx) => (
                <button
                  key={idx}
                  type="button"
                  onClick={() => onSelectClarifying?.(cq)}
                  className="inline-flex items-center gap-1.5 text-left px-3 py-1.5 rounded-lg bg-white hover:bg-blue-700 hover:text-white border border-blue-200 hover:border-blue-700 text-[13px] font-medium text-slate-800 transition shadow-sm"
                >
                  <span>{cq}</span>
                  <ArrowRight className="w-3.5 h-3.5 shrink-0 opacity-70" />
                </button>
              ))}
            </div>
          )}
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
  const [searchParams, setSearchParams] = useSearchParams()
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
  const [asOfDate, setAsOfDate] = useState('')
  const [formModalState, setFormModalState] = useState<{
    open: boolean
    templateId?: string
    incident?: string
    citations?: { citation: string; content?: string }[]
  }>({ open: false })
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const [viewer, setViewer] = useState<ViewerState | null>(null)
  const [expandedCitations, setExpandedCitations] = useState<Record<string, boolean>>({})
  const [expandedRelated, setExpandedRelated] = useState<Record<string, boolean>>({})
  const [largeFont, setLargeFont] = useState<boolean>(() => {
    try {
      return localStorage.getItem('legalvn_large_font') === '1'
    } catch {
      return false
    }
  })
  const [feedbackMap, setFeedbackMap] = useState<Record<string, 'up' | 'down'>>({})
  const [downReasonFor, setDownReasonFor] = useState<string | null>(null)
  const [downComment, setDownComment] = useState('')
  const [copiedId, setCopiedId] = useState<string | null>(null)
  const [uploadNotice, setUploadNotice] = useState<{ type: 'info' | 'error'; text: string } | null>(null)
  const [showDeleteAllConfirm, setShowDeleteAllConfirm] = useState(false)
  const [deletingAll, setDeletingAll] = useState(false)
  const bottomRef = useRef<HTMLDivElement>(null)
  const msgRefs = useRef<Record<string, HTMLDivElement | null>>({})
  const inputRef = useRef<HTMLInputElement>(null)

  const toggleLargeFont = () => {
    setLargeFont((prev) => {
      const next = !prev
      try {
        localStorage.setItem('legalvn_large_font', next ? '1' : '0')
      } catch {
        // ignore
      }
      return next
    })
  }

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

  const handleDeleteAllSessions = () => {
    if (!user || sessions.length === 0) return
    setShowDeleteAllConfirm(true)
  }

  const confirmDeleteAllSessions = async () => {
    setDeletingAll(true)
    try {
      const resp = await authFetch('/api/chat/sessions', { method: 'DELETE' })
      if (resp.ok) {
        setSessions([])
        setActiveSessionId(null)
        setMessages([])
      }
    } finally {
      setDeletingAll(false)
      setShowDeleteAllConfirm(false)
    }
  }

  const handleCopyAnswer = async (msg: ChatMsg) => {
    try {
      const cites = (msg.citations || []).map((c) => `- ${c.citation}`).join('\n')
      const content = cites ? `${msg.text}\n\nCăn cứ pháp lý:\n${cites}` : msg.text
      await navigator.clipboard.writeText(content)
      setCopiedId(msg.id)
      setTimeout(() => setCopiedId((cur) => (cur === msg.id ? null : cur)), 2000)
    } catch {
      // ignore clipboard errors
    }
  }

  const submitFeedback = async (msg: ChatMsg, rating: 'up' | 'down', reason?: string, comment?: string) => {
    setFeedbackMap((prev) => ({ ...prev, [msg.id]: rating }))
    if (rating === 'up') {
      setDownReasonFor(null)
    }
    try {
      await authFetch('/api/chat/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message_id: msg.id,
          session_id: activeSessionId,
          question: msg.question || '',
          answer_preview: (msg.text || '').slice(0, 400),
          rating,
          reason: reason || null,
          comment: comment || null,
        }),
      })
    } catch {
      // non-blocking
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
    const qParam = searchParams.get('q')
    if (qParam && qParam.trim()) {
      setInput(qParam.trim())
      setSearchParams({}, { replace: true })
      setTimeout(() => inputRef.current?.focus(), 100)
    }
  }, [searchParams, setSearchParams])

  const scrollToMessageTop = (msgId: string) => {
    requestAnimationFrame(() => {
      setTimeout(() => {
        msgRefs.current[msgId]?.scrollIntoView({ behavior: 'smooth', block: 'start' })
      }, 40)
    })
  }

  const sendQuestion = async (questionText: string) => {
    const q = questionText.trim()
    if (!q || loading) return

    const userMsg: ChatMsg = { id: `u_${Date.now()}`, role: 'user', text: q }
    const asstId = `a_${Date.now() + 1}`
    setMessages((prev) => [
      ...prev,
      userMsg,
      {
        id: asstId,
        role: 'assistant',
        text: '',
        question: q,
        citations: [],
        keyBadges: [],
        matchTerms: [],
        isPending: true,
      },
    ])
    setInput('')
    setLoading(true)
    scrollToMessageTop(userMsg.id)

    const recentHistory = messages
      .filter((m) => m.text && m.text.trim().length > 0)
      .slice(-6)
      .map((m) => ({ role: m.role, content: m.text.slice(0, 400) }))

    // Gom trọn vẹn 100% câu trả lời + căn cứ pháp lý trước khi hiển thị (tránh hiện căn cứ trước rồi tụt màn hình xuống đáy)
    const assembled: Partial<ChatMsg> = {
      text: '',
      citations: [],
      relatedDocuments: [],
      calculations: null,
      clarifyingQuestions: [],
      piiRedactedTypes: [],
      keyBadges: [],
      matchTerms: [],
      verification: null,
      mode: undefined,
    }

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
          as_of_date: asOfDate || null,
          top_k: 5,
          stream: true,
        }),
      })

      if (!resp.ok || !resp.body) {
        if (resp.status === 429) {
          const errData = await resp.json().catch(() => ({}))
          throw new Error(
            errData.detail ||
              'Bạn đã gửi quá nhiều yêu cầu liên tiếp. Vui lòng đợi một chút rồi thử lại.',
          )
        }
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
              const cits: Citation[] = ev.citations || []
              if (cits.length > 0 && cits[0].document_id) {
                const topDocId = cits[0].document_id
                const docArts = cits
                  .filter((x) => x.document_id === topDocId && x.dieu_so)
                  .map((x) => x.dieu_so as string)
                prefetchOfficialPdfInfo(topDocId, docArts)
              }
              assembled.citations = ev.citations || []
              assembled.relatedDocuments = ev.related_documents || []
              assembled.calculations = ev.calculations || null
              assembled.clarifyingQuestions = ev.clarifying_questions || []
              assembled.piiRedactedTypes = ev.pii_redacted_types || []
              assembled.keyBadges = ev.key_badges || []
              assembled.matchTerms = ev.match_terms || []
              assembled.mode = ev.mode
            } else if (ev.type === 'token') {
              assembled.text = (assembled.text || '') + (ev.text || '')
            } else if (ev.type === 'verification' && ev.verification) {
              assembled.verification = ev.verification
            } else if (ev.type === 'clear_citations') {
              assembled.citations = []
              assembled.relatedDocuments = []
              assembled.keyBadges = []
              assembled.matchTerms = []
              assembled.verification = null
            } else if (ev.type === 'done' && user) {
              reloadSessions()
            }
          } catch {
            // ignore malformed chunk
          }
        }
      }

      // Hiển thị đầy đủ 100% từ trên xuống và đặt trọng tâm màn hình ngay đầu câu trả lời
      setMessages((prev) =>
        prev.map((m) =>
          m.id === asstId ? { ...m, ...assembled, isPending: false } : m,
        ),
      )
      scrollToMessageTop(asstId)
    } catch (err: any) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === asstId
            ? { ...m, text: `Lỗi: ${err.message || 'Không thể xử lý câu hỏi.'}`, isPending: false }
            : m,
        ),
      )
      scrollToMessageTop(asstId)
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
    <div className="h-screen flex flex-col overflow-hidden bg-slate-50 text-slate-900">
      {/* Unified Top Bar — cố định 100% vị trí Logo & Nav trên mọi trang */}
      <PublicTopBar onOpenFormModal={() => setFormModalState({ open: true })} />

      {/* Body: Left Chat History Rail + Right Main Chat Workspace */}
      <div className="flex-1 flex min-h-0 overflow-hidden relative">
        <aside
          className={`${
            sidebarOpen ? 'w-68 sm:w-72' : 'w-0 overflow-hidden border-r-0'
          } shrink-0 bg-white border-r border-slate-200 flex flex-col transition-all duration-200`}
        >
          {/* New Chat button + nút ẩn sidebar nằm gọn ngay trong sidebar */}
          <div className="p-3 flex items-center gap-2 shrink-0">
            <button
              onClick={handleNewChat}
              className="flex-1 inline-flex items-center justify-center gap-2 px-3 py-2.5 rounded-xl bg-blue-600 text-white text-sm font-semibold hover:bg-blue-700 transition shadow-sm shadow-blue-600/20"
            >
              <Plus className="w-4 h-4" />
              Cuộc trò chuyện mới
            </button>
            <button
              type="button"
              onClick={() => setSidebarOpen(false)}
              title="Thu gọn thanh lịch sử"
              className="p-2.5 rounded-xl border border-slate-200 bg-slate-50 text-slate-500 hover:text-slate-900 hover:bg-slate-100 transition shrink-0"
            >
              <PanelLeft className="w-4 h-4" />
            </button>
          </div>

        {/* Saved Sessions list */}
        <div className="flex-1 overflow-y-auto px-3 pb-3">
          {user ? (
            <div className="space-y-1">
              <div className="flex items-center justify-between px-2 py-1.5">
                <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                  Lịch sử đã lưu ({sessions.length})
                </span>
                {sessions.length > 0 && (
                  <button
                    type="button"
                    onClick={handleDeleteAllSessions}
                    title="Xóa toàn bộ lịch sử trò chuyện"
                    className="text-[11px] font-medium text-slate-400 hover:text-red-600 transition"
                  >
                    Xóa tất cả
                  </button>
                )}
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

        {/* Sidebar Footer: User Profile gọn gàng */}
        <div className="border-t border-slate-200 p-3 shrink-0 bg-slate-50/70">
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
        </div>
      </aside>

      {/* Right Main Chat Workspace */}
      <div className="flex-1 flex flex-col min-w-0 min-h-0 relative">
        {!sidebarOpen && (
          <button
            type="button"
            onClick={() => setSidebarOpen(true)}
            title="Mở lịch sử trò chuyện"
            className="absolute top-3 left-3 z-20 inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl bg-white border border-slate-200 shadow-sm text-xs font-semibold text-slate-600 hover:text-blue-700 hover:border-blue-300 transition"
          >
            <PanelLeft className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Lịch sử</span>
          </button>
        )}
        {/* Scrollable Messages Viewport */}
        <main className="flex-1 overflow-y-auto px-4 sm:px-8 py-6">
          <div
            className="max-w-4xl mx-auto w-full flex flex-col min-h-full"
            style={largeFont ? { zoom: 1.12 } : undefined}
          >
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
              <div className="my-auto py-8 max-w-3xl mx-auto w-full space-y-7">
                <div className="text-center space-y-2.5">
                  <div className="w-12 h-12 rounded-2xl bg-gradient-to-br from-blue-600 to-indigo-700 flex items-center justify-center shadow-md shadow-blue-600/20 mx-auto">
                    <Scale className="w-6 h-6 text-white" />
                  </div>
                  <h2 className="text-2xl sm:text-3xl font-extrabold text-slate-900 tracking-tight">
                    Hỏi đáp Pháp luật Việt Nam
                  </h2>
                  <p className="text-sm text-slate-500">
                    Trả lời ngắn gọn kèm trích dẫn Điều/Khoản & mở thẳng văn bản gốc.
                  </p>
                </div>

                {/* 6 câu hỏi gợi ý gọn gàng, dễ chọn */}
                <div className="grid sm:grid-cols-2 gap-2.5">
                  {LIFE_SCENARIO_GROUPS.flatMap((g) => g.questions)
                    .slice(0, 6)
                    .map((sq, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => sendQuestion(sq)}
                        className="group text-left px-4 py-3 rounded-2xl bg-white hover:bg-blue-50/70 border border-slate-200/90 hover:border-blue-300 shadow-sm hover:shadow transition flex items-center justify-between gap-2.5"
                      >
                        <span className="text-[13.5px] font-medium text-slate-700 group-hover:text-blue-900 leading-snug">
                          {sq}
                        </span>
                        <ArrowRight className="w-4 h-4 text-slate-300 group-hover:text-blue-600 group-hover:translate-x-0.5 transition shrink-0" />
                      </button>
                    ))}
                </div>
              </div>
            ) : (
              <div className="space-y-6 pb-4">
                {messages.map((m) => (
                  <div
                    key={m.id}
                    ref={(el) => {
                      msgRefs.current[m.id] = el
                    }}
                    className={`flex scroll-mt-4 ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}
                  >
                    {m.role === 'user' ? (
                      <div className="max-w-[82%] rounded-2xl rounded-br-sm px-5 py-3.5 text-[15.5px] bg-gradient-to-r from-blue-600 to-indigo-600 text-white shadow-sm leading-relaxed">
                        {m.text}
                      </div>
                    ) : m.isPending ? (
                      <div className="w-full bg-white border border-blue-200/80 rounded-2xl shadow-sm p-5 flex items-center gap-3.5">
                        <div className="w-9 h-9 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center shrink-0">
                          <Scale className="w-4 h-4 animate-pulse" />
                        </div>
                        <div className="min-w-0">
                          <div className="text-sm font-bold text-slate-800">
                            Đang tra cứu văn bản pháp luật & tổng hợp câu trả lời...
                          </div>
                          <div className="text-xs text-slate-500 mt-0.5">
                            Hệ thống đang đối chiếu Điều/Khoản và kiểm chứng trích dẫn trước khi hiển thị đầy đủ.
                          </div>
                        </div>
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
                              {m.mode === 'calculator_fast'
                                ? 'Tính toán Pháp lý nhanh'
                                : m.mode === 'recent_laws_fast'
                                  ? 'Tra cứu nhanh CSDL'
                                  : m.mode === 'gemini'
                                    ? 'Gemini Legal RAG'
                                    : m.mode === 'claude'
                                      ? 'Claude RAG'
                                      : 'Trích xuất căn cứ trực tiếp'}
                            </span>
                          </div>
                        </div>

                        {/* Formatted Answer Body */}
                        <div className="p-5">
                          {/* Plan 4: Thông báo đã ẩn dữ liệu cá nhân nhạy cảm (NĐ 13/2023/NĐ-CP) */}
                          {m.piiRedactedTypes && m.piiRedactedTypes.length > 0 && (
                            <div className="mb-4 px-3.5 py-2 rounded-xl bg-blue-50 border border-blue-200 text-xs text-blue-900 flex items-center gap-2">
                              <Lock className="w-3.5 h-3.5 text-blue-700 shrink-0" />
                              <span>
                                Hệ thống đã tự động ẩn thông tin cá nhân nhạy cảm ({m.piiRedactedTypes.join(', ')}) trước khi gửi sang AI theo Nghị định 13/2023/NĐ-CP.
                              </span>
                            </div>
                          )}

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
                              clarifyingQuestions={m.clarifyingQuestions || []}
                              questionText={m.question || ''}
                              disabled={loading}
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

                          {/* Compact Collapsible Legal Source Citations — Gộp theo Văn bản (mỗi luật 1 thẻ duy nhất, hiển thị toàn bộ Điều được trích dẫn bên trong!) */}
                          {m.citations && m.citations.length > 0 && (() => {
                            const groupedMap = new Map<
                              number,
                              {
                                document_id: number
                                document_name: string
                                so_hieu?: string | null
                                co_quan_ban_hanh?: string
                                url?: string
                                items: Citation[]
                                articles: string[]
                              }
                            >()
                            for (const c of m.citations) {
                              let g = groupedMap.get(c.document_id)
                              if (!g) {
                                g = {
                                  document_id: c.document_id,
                                  document_name: c.document_name,
                                  so_hieu: c.so_hieu,
                                  co_quan_ban_hanh: c.co_quan_ban_hanh,
                                  url: c.url,
                                  items: [],
                                  articles: [],
                                }
                                groupedMap.set(c.document_id, g)
                              }
                              g.items.push(c)
                              if (c.dieu_so && !g.articles.includes(c.dieu_so)) {
                                g.articles.push(c.dieu_so)
                              }
                            }
                            const groupedDocs = Array.from(groupedMap.values())
                            const totalHighlightedArticles = m.citations.filter((c) => Boolean(c.dieu_so)).length
                            const showAllCit = Boolean(expandedCitations[m.id])
                            const visibleGroups = showAllCit ? groupedDocs : groupedDocs.slice(0, 2)
                            const hiddenCount = groupedDocs.length - visibleGroups.length
                            return (
                              <div className="mt-5 pt-4 border-t border-slate-200">
                                <div className="flex items-center justify-between mb-3">
                                  <div className="flex items-center gap-2 text-[13.5px] font-bold uppercase tracking-wide text-slate-800">
                                    <Landmark className="w-4 h-4 text-blue-700" />
                                    {totalHighlightedArticles > 0
                                      ? `Căn cứ pháp lý trích dẫn (${groupedDocs.length} văn bản • ${totalHighlightedArticles} điều khoản)`
                                      : `Văn bản pháp lý liên quan (${groupedDocs.length} văn bản)`}
                                  </div>
                                  <span className="text-xs text-slate-500 hidden sm:inline">
                                    {totalHighlightedArticles > 0
                                      ? 'Bấm vào từng Điều để mở PDF & nhảy đúng vị trí highlight'
                                      : 'Bấm vào văn bản để xem toàn văn & ngày hiệu lực'}
                                  </span>
                                </div>

                                <div className={`grid gap-3 ${visibleGroups.length > 1 ? 'sm:grid-cols-2' : 'grid-cols-1'}`}>
                                  {visibleGroups.map((g, i) => {
                                    const primaryCit = g.items[0]
                                    return (
                                      <div
                                        key={g.document_id}
                                        className="group rounded-xl border border-slate-200 hover:border-blue-400 bg-slate-50/70 hover:bg-blue-50/30 p-4 transition flex flex-col justify-between gap-3"
                                      >
                                        <div>
                                          <div className="flex items-center justify-between gap-2">
                                            <span className="inline-flex items-center gap-1 text-xs font-bold uppercase px-2.5 py-0.5 rounded bg-blue-100 text-blue-800">
                                              [{i + 1}] {g.co_quan_ban_hanh || 'Pháp luật'}
                                            </span>
                                            {g.so_hieu && (
                                              <span className="text-xs font-mono font-semibold text-slate-600">{g.so_hieu}</span>
                                            )}
                                          </div>
                                          <div className="font-bold text-[15px] text-slate-900 mt-2 leading-snug">
                                            {g.document_name}
                                          </div>
                                          {(primaryCit?.ngay_ban_hanh || primaryCit?.ngay_hieu_luc) && (
                                            <div className="mt-1.5 flex items-center flex-wrap gap-x-3 gap-y-1 text-[11.5px] text-slate-500">
                                              <span className="inline-flex items-center gap-1">
                                                <Calendar className="w-3.5 h-3.5 text-slate-400" />
                                                {primaryCit.ngay_ban_hanh ? `Ban hành: ${primaryCit.ngay_ban_hanh}` : ''}
                                              </span>
                                              {primaryCit.ngay_hieu_luc && (
                                                <span>• Hiệu lực: {primaryCit.ngay_hieu_luc}</span>
                                              )}
                                            </div>
                                          )}

                                          {/* Toàn bộ các Điều khoản được trích dẫn trong văn bản này (hoặc tóm tắt nhanh nếu chưa có Điều highlight) */}
                                          {g.items.some(
                                            (cit) =>
                                              Boolean(cit.dieu_so) ||
                                              Boolean(cit.key_excerpt && !cit.key_excerpt.startsWith('Ban hành:')),
                                          ) && (
                                            <div className="mt-2.5 space-y-1.5">
                                              {g.items.map((cit) => (
                                                <button
                                                  key={cit.chunk_id}
                                                  type="button"
                                                  onClick={() => openOfficialDocument(m, cit)}
                                                  className="w-full text-left px-2.5 py-1.5 rounded-lg bg-white hover:bg-amber-50 border border-slate-200 hover:border-amber-400 transition"
                                                >
                                                  <div className="flex items-center gap-2">
                                                    {cit.dieu_so && (
                                                      <span className="shrink-0 text-[11px] font-bold px-2 py-0.5 rounded bg-amber-200 text-slate-900">
                                                        Điều {cit.dieu_so}
                                                      </span>
                                                    )}
                                                    <span className="text-[13px] text-slate-700 line-clamp-2">
                                                      {cit.key_excerpt || cit.snippet}
                                                    </span>
                                                  </div>
                                                </button>
                                              ))}
                                            </div>
                                          )}
                                        </div>

                                        <div className="flex items-center justify-between pt-2.5 border-t border-slate-200/70 gap-2">
                                          <button
                                            type="button"
                                            onClick={() => openOfficialDocument(m, primaryCit)}
                                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-400 hover:bg-amber-500 text-slate-950 font-semibold text-[13px] transition shadow-sm"
                                          >
                                            <FileSearch className="w-4 h-4" />
                                            {g.articles.length > 0
                                              ? `Mở văn bản (${g.articles.length} đoạn highlight)`
                                              : 'Mở xem văn bản'}
                                          </button>
                                          {g.url && (
                                            <a
                                              href={g.url}
                                              target="_blank"
                                              rel="noreferrer"
                                              className="inline-flex items-center gap-1 text-xs text-blue-700 hover:underline truncate max-w-[160px]"
                                            >
                                              {getSourceHostLabel(g.url)} <ExternalLink className="w-3.5 h-3.5 shrink-0" />
                                            </a>
                                          )}
                                        </div>
                                      </div>
                                    )
                                  })}
                                </div>

                                {groupedDocs.length > 2 && (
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
                                        Xem thêm {hiddenCount} văn bản pháp lý khác <ChevronDown className="w-3.5 h-3.5" />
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

                          {/* Plan 4 & 5: Thanh hành động (Hữu ích / Cần cải thiện / Sao chép) */}
                          {m.text && !loading && (
                            <div className="mt-4 pt-3 border-t border-slate-100 space-y-2.5">
                              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                                <div className="flex items-center gap-2">
                                  <span>Câu trả lời này có hữu ích không?</span>
                                  <button
                                    type="button"
                                    onClick={() => submitFeedback(m, 'up')}
                                    className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border transition ${
                                      feedbackMap[m.id] === 'up'
                                        ? 'bg-blue-700 text-white border-blue-700 font-semibold'
                                        : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
                                    }`}
                                  >
                                    <ThumbsUp className="w-3.5 h-3.5" />
                                    Hữu ích
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setFeedbackMap((prev) => ({ ...prev, [m.id]: 'down' }))
                                      setDownReasonFor((cur) => (cur === m.id ? null : m.id))
                                      setDownComment('')
                                    }}
                                    className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border transition ${
                                      feedbackMap[m.id] === 'down'
                                        ? 'bg-red-600 text-white border-red-600 font-semibold'
                                        : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
                                    }`}
                                  >
                                    <ThumbsDown className="w-3.5 h-3.5" />
                                    Chưa chính xác
                                  </button>
                                </div>
                                <div className="flex items-center gap-1.5">
                                  {(m.citations || []).length > 0 && (
                                    <button
                                      type="button"
                                      onClick={() => {
                                        const qLow = (m.question || '').toLowerCase()
                                        let tpl = 'khieu_nai_duoi_viec'
                                        if (qLow.includes('ly hôn') || qLow.includes('nuôi con')) tpl = 'don_ly_hon'
                                        else if (qLow.includes('thuê nhà') || qLow.includes('chủ nhà') || qLow.includes('cọc')) tpl = 'tranh_chap_thue_nha'
                                        else if (qLow.includes('đèn đỏ') || qLow.includes('giao thông') || qLow.includes('phạt')) tpl = 'khieu_nai_phat_giao_thong'
                                        else if (qLow.includes('vay') || qLow.includes('nợ') || qLow.includes('lãi suất')) tpl = 'khoi_kien_vay_no'
                                        setFormModalState({
                                          open: true,
                                          templateId: tpl,
                                          incident: m.question || '',
                                          citations: (m.citations || []).slice(0, 4).map((c) => ({
                                            citation: c.citation,
                                            content: c.snippet || '',
                                          })),
                                        })
                                      }}
                                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 font-semibold transition"
                                    >
                                      <FileSignature className="w-3.5 h-3.5" />
                                      Tạo đơn (.DOCX)
                                    </button>
                                  )}
                                  <button
                                    type="button"
                                    onClick={() => handleCopyAnswer(m)}
                                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 transition"
                                  >
                                    {copiedId === m.id ? (
                                      <>
                                        <Check className="w-3.5 h-3.5 text-blue-700" />
                                        Đã sao chép
                                      </>
                                    ) : (
                                      <>
                                        <Copy className="w-3.5 h-3.5" />
                                        Sao chép
                                      </>
                                    )}
                                  </button>
                                </div>
                              </div>

                              {downReasonFor === m.id && (
                                <div className="rounded-xl bg-slate-50 border border-slate-200 p-3 space-y-2 text-xs">
                                  <div className="font-semibold text-slate-800">
                                    Vui lòng chọn lý do để hệ thống cải thiện độ chính xác:
                                  </div>
                                  <div className="flex flex-wrap gap-1.5">
                                    {[
                                      { code: 'wrong_citation', label: 'Trích dẫn sai điều luật' },
                                      { code: 'outdated_law', label: 'Luật đã hết hiệu lực' },
                                      { code: 'incomplete', label: 'Thiếu trường hợp / thiếu ý' },
                                      { code: 'unclear', label: 'Khó hiểu' },
                                    ].map((r) => (
                                      <button
                                        key={r.code}
                                        type="button"
                                        onClick={() => {
                                          submitFeedback(m, 'down', r.code, downComment)
                                          setDownReasonFor(null)
                                        }}
                                        className="px-2.5 py-1 rounded-lg bg-white border border-slate-300 hover:border-blue-600 hover:text-blue-700 font-medium text-slate-700 transition"
                                      >
                                        {r.label}
                                      </button>
                                    ))}
                                  </div>
                                  <input
                                    type="text"
                                    value={downComment}
                                    onChange={(e) => setDownComment(e.target.value)}
                                    placeholder="Ghi chú thêm (tùy chọn) rồi bấm chọn lý do ở trên..."
                                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs text-slate-800 focus:outline-none focus:ring-1 focus:ring-blue-500"
                                  />
                                </div>
                              )}
                            </div>
                          )}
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
          {uploadNotice && (
            <div
              className={`max-w-6xl mx-auto mb-2 px-3.5 py-2 rounded-xl text-xs flex items-center justify-between gap-2 border ${
                uploadNotice.type === 'error'
                  ? 'bg-red-50 border-red-200 text-red-800'
                  : 'bg-blue-50 border-blue-200 text-blue-900'
              }`}
            >
              <span>{uploadNotice.text}</span>
              <button
                type="button"
                onClick={() => setUploadNotice(null)}
                className="font-bold hover:underline shrink-0"
              >
                Đóng
              </button>
            </div>
          )}
          <form
            onSubmit={(e) => {
              e.preventDefault()
              setUploadNotice(null)
              sendQuestion(input)
            }}
            className="max-w-6xl mx-auto flex items-center gap-1.5 rounded-2xl border border-slate-300 bg-white p-2 pl-2.5 shadow-sm focus-within:border-blue-500 focus-within:ring-2 focus-within:ring-blue-500/20 transition"
          >
            <FileAnalyzeButton
              disabled={loading}
              onAnalyzed={(prompt, fileInfo) => {
                const piiNote =
                  fileInfo.piiTypes.length > 0
                    ? ` (đã ẩn dữ liệu cá nhân: ${fileInfo.piiTypes.join(', ')})`
                    : ''
                setUploadNotice({
                  type: 'info',
                  text: `Đã trích xuất "${fileInfo.filename}" (${fileInfo.docTypeHint})${piiNote} — đang đối chiếu quy định pháp luật...`,
                })
                sendQuestion(prompt)
              }}
              onError={(msg) => setUploadNotice({ type: 'error', text: msg })}
            />
            <VoiceInputButton
              disabled={loading}
              onTranscript={(transcript) => {
                setInput((prev) => (prev ? `${prev} ${transcript}` : transcript))
                setTimeout(() => inputRef.current?.focus(), 50)
              }}
            />
            <input
              ref={inputRef}
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Nhập câu hỏi, bấm micro nói tiếng Việt, hoặc đính kèm Hợp đồng / Biên bản (<=5MB)..."
              className="flex-1 py-2 px-1 text-[15.5px] bg-transparent text-slate-900 placeholder:text-slate-400 focus:outline-none"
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
      </div>

      {/* Custom Confirm Modal (thay thế window.confirm mặc định của trình duyệt) */}
      <ConfirmDialog
        open={showDeleteAllConfirm}
        title="Xóa toàn bộ lịch sử trò chuyện?"
        message={`Bạn sắp xóa vĩnh viễn ${sessions.length} cuộc trò chuyện đã lưu. Hành động này không thể hoàn tác.`}
        confirmLabel="Xóa tất cả"
        cancelLabel="Giữ lại"
        variant="danger"
        loading={deletingAll}
        onConfirm={confirmDeleteAllSessions}
        onCancel={() => setShowDeleteAllConfirm(false)}
      />

      {/* Auto Legal Form (.DOCX) Generator Modal */}
      <LegalFormModal
        open={formModalState.open}
        onClose={() => setFormModalState({ open: false })}
        initialTemplateId={formModalState.templateId}
        initialIncident={formModalState.incident}
        verifiedCitations={formModalState.citations}
      />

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
