import { AlertTriangle, BookOpen, CheckCircle2, Copy, FileUp, Loader2, ShieldAlert, ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import LegalDocumentViewerModal from '../components/LegalDocumentViewerModal'
import LegalFormModal from '../components/LegalFormModal'
import PublicNavBar from '../components/PublicNavBar'

interface ScannedClause {
  id: string
  index: number
  text: string
  status: 'danger' | 'warning' | 'safe'
  rule_id?: string | null
  issue_title?: string | null
  explanation?: string | null
  legal_basis?: string | null
  so_hieu?: string | null
  document_id?: number | null
  dieu_so?: string | null
  suggested_rewrite?: string | null
}

interface ScanResult {
  contract_type: string
  safety_score: number
  risk_level: string
  total_clauses: number
  danger_count: number
  warning_count: number
  safe_count: number
  pii_redacted_types: string[]
  filename?: string
  clauses: ScannedClause[]
}

const SAMPLE_LABOR_CONTRACT = `HỢP ĐỒNG LAO ĐỘNG
Điều 1. Thời gian thử việc là 90 ngày kể từ ngày ký hợp đồng; mức lương thử việc là 70% mức lương chính thức.
Điều 2. Công ty giữ bản chính bằng tốt nghiệp đại học và CCCD của người lao động trong suốt thời gian làm việc để bảo đảm cam kết gắn bó.
Điều 3. Người lao động tự túc đóng bảo hiểm xã hội, công ty không đóng bảo hiểm xã hội bắt buộc.
Điều 4. Nếu nhân viên đi muộn hoặc vi phạm nội quy sẽ bị phạt tiền và cắt lương 50% tháng đó.
Điều 5. Công ty có quyền chấm dứt hợp đồng lao động bất cứ lúc nào mà không cần báo trước và không cần lý do.
Điều 6. Người lao động cam kết từ bỏ quyền khiếu nại và không được khởi kiện ra Tòa án khi có tranh chấp.
Điều 7. Thời giờ làm việc từ thứ Hai đến thứ Sáu, 8 giờ/ngày, nghỉ trưa 1 giờ.`

const SAMPLE_RENTAL_CONTRACT = `HỢP ĐỒNG THUÊ NHÀ Ở
Điều 1. Thời hạn thuê nhà là 24 tháng, tiền đặt cọc là 20.000.000 đồng.
Điều 2. Bên cho thuê có quyền lấy lại nhà trong vòng 5 ngày bất cứ lúc nào nếu muốn bán nhà mà không cần báo trước.
Điều 3. Bên thuê sẽ mất toàn bộ tiền cọc trong mọi trường hợp kể cả khi chủ nhà bán nhà trước hạn.
Điều 4. Bên cho thuê toàn quyền thay đổi giá thuê nhà hàng tháng không cần đồng ý của bên thuê.
Điều 5. Bên thuê có trách nhiệm giữ gìn tài sản và thanh toán tiền điện nước đúng hạn.`

export default function ContractScannerPage() {
  const [text, setText] = useState(SAMPLE_LABOR_CONTRACT)
  const [contractType, setContractType] = useState('auto')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<ScanResult | null>(null)
  const [selectedClauseId, setSelectedClauseId] = useState<string | null>(null)
  const [copiedId, setCopiedId] = useState<string | null>(null)
  const [showFormModal, setShowFormModal] = useState(false)
  const [pdfModal, setPdfModal] = useState<{ docId: number; dieuSo: string } | null>(null)

  const handleScanText = async () => {
    if (text.trim().length < 20) {
      setError('Vui lòng nhập hoặc dán nội dung hợp đồng tối thiểu 20 ký tự.')
      return
    }
    setLoading(true)
    setError('')
    try {
      const resp = await fetch('/api/tools/contract-scan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, contract_type: contractType }),
      })
      if (!resp.ok) {
        const ed = await resp.json().catch(() => ({}))
        throw new Error(ed.detail || 'Lỗi quét hợp đồng')
      }
      const data: ScanResult = await resp.json()
      setResult(data)
      const firstIssue = data.clauses.find((c) => c.status !== 'safe')
      setSelectedClauseId(firstIssue?.id || null)
    } catch (err: any) {
      setError(err.message || 'Không thể quét hợp đồng')
    } finally {
      setLoading(false)
    }
  }

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setLoading(true)
    setError('')
    try {
      const fd = new FormData()
      fd.append('file', file)
      fd.append('contract_type', contractType)
      const resp = await fetch('/api/tools/contract-scan/upload', { method: 'POST', body: fd })
      if (!resp.ok) {
        const ed = await resp.json().catch(() => ({}))
        throw new Error(ed.detail || 'Không thể phân tích tệp hợp đồng')
      }
      const data: ScanResult = await resp.json()
      setResult(data)
      setText(data.clauses.map((c) => c.text).join('\n'))
      const firstIssue = data.clauses.find((c) => c.status !== 'safe')
      setSelectedClauseId(firstIssue?.id || null)
    } catch (err: any) {
      setError(err.message || 'Lỗi tải tệp hợp đồng')
    } finally {
      setLoading(false)
      e.target.value = ''
    }
  }

  const copyRewrite = (id: string, rewrite: string) => {
    navigator.clipboard.writeText(rewrite).catch(() => {})
    setCopiedId(id)
    setTimeout(() => setCopiedId(null), 1800)
  }

  const issueClauses = (result?.clauses || []).filter((c) => c.status !== 'safe')

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col">
      <PublicNavBar onOpenFormModal={() => setShowFormModal(true)} />

      <main className="max-w-7xl w-full mx-auto px-4 sm:px-6 py-6 space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
              <ShieldAlert className="w-6 h-6 text-red-600" />
              Máy quét Rủi ro Hợp đồng kiểu Redline (Contract Risk Scanner)
            </h1>
            <p className="text-sm text-slate-600 mt-1">
              Tự động ẩn danh PII (NĐ 13/2023), tô đỏ điều khoản trái luật, chấm điểm an toàn, gắn link PDF điều luật gốc và gợi ý câu sửa đúng luật.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setText(SAMPLE_LABOR_CONTRACT)}
              className="text-xs px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 font-medium"
            >
              Mẫu HĐ Lao động lỗi
            </button>
            <button
              type="button"
              onClick={() => setText(SAMPLE_RENTAL_CONTRACT)}
              className="text-xs px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 font-medium"
            >
              Mẫu HĐ Thuê nhà lỗi
            </button>
          </div>
        </div>

        {/* Input Panel */}
        <div className="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <label className="text-xs font-semibold text-slate-700">Loại hợp đồng:</label>
              <select
                value={contractType}
                onChange={(e) => setContractType(e.target.value)}
                className="border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs bg-white"
              >
                <option value="auto">Tự động nhận diện</option>
                <option value="lao_dong">Hợp đồng Lao động</option>
                <option value="thue_nha">Hợp đồng Thuê nhà</option>
                <option value="vay_tien">Hợp đồng Vay tiền / Dân sự</option>
              </select>
            </div>
            <div className="flex items-center gap-2">
              <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-blue-200 bg-blue-50 hover:bg-blue-100 text-blue-700 text-xs font-semibold cursor-pointer">
                <FileUp className="w-4 h-4" />
                Tải file PDF / DOCX / Ảnh (&lt;=5MB)
                <input type="file" accept=".pdf,.docx,.png,.jpg,.jpeg" onChange={handleFileUpload} className="hidden" />
              </label>
              <button
                type="button"
                onClick={handleScanText}
                disabled={loading}
                className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-red-600 hover:bg-red-700 text-white text-xs sm:text-sm font-semibold disabled:opacity-50"
              >
                {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <ShieldAlert className="w-4 h-4" />}
                Quét rủi ro Redline
              </button>
            </div>
          </div>

          <textarea
            rows={6}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Dán toàn bộ nội dung hợp đồng cần kiểm tra vào đây..."
            className="w-full border border-slate-300 rounded-lg p-3 text-sm font-mono leading-relaxed"
          />
        </div>

        {error && (
          <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-sm">{error}</div>
        )}

        {/* Split View Redline Result */}
        {result && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
            {/* Bên trái: Hợp đồng gốc tô màu Redline */}
            <div className="lg:col-span-7 bg-white rounded-xl border border-slate-200 overflow-hidden shadow-sm">
              <div className="px-4 py-3 bg-slate-900 text-white flex items-center justify-between">
                <span className="text-sm font-bold">
                  Bản Redline Hợp đồng ({result.total_clauses} điều khoản)
                </span>
                {result.pii_redacted_types.length > 0 && (
                  <span className="text-[11px] px-2 py-0.5 rounded bg-emerald-600 text-white font-medium">
                    Đã ẩn danh PII: {result.pii_redacted_types.join(', ')}
                  </span>
                )}
              </div>
              <div className="p-4 space-y-2.5 max-h-[68vh] overflow-y-auto">
                {result.clauses.map((c) => {
                  const isSel = selectedClauseId === c.id
                  const boxCls =
                    c.status === 'danger'
                      ? 'bg-red-50 border-red-400 text-red-950'
                      : c.status === 'warning'
                        ? 'bg-amber-50 border-amber-400 text-amber-950'
                        : 'bg-emerald-50/40 border-emerald-200 text-slate-800'
                  return (
                    <div
                      key={c.id}
                      onClick={() => setSelectedClauseId(c.id)}
                      className={`p-3 rounded-lg border-l-4 cursor-pointer transition text-sm leading-relaxed ${boxCls} ${
                        isSel ? 'ring-2 ring-blue-500 shadow-sm' : ''
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2 mb-1">
                        <span className="text-[11px] font-bold uppercase">
                          {c.status === 'danger'
                            ? '⛔ Trái luật'
                            : c.status === 'warning'
                              ? '⚠️ Bất lợi / Cần sửa'
                              : '✅ An toàn'}
                        </span>
                        {c.legal_basis && (
                          <span className="text-[11px] font-semibold text-blue-700">{c.legal_basis}</span>
                        )}
                      </div>
                      <div className="whitespace-pre-wrap">{c.text}</div>
                    </div>
                  )
                })}
              </div>
            </div>

            {/* Bên phải: Điểm an toàn + Danh sách lỗi + Câu sửa chuẩn */}
            <div className="lg:col-span-5 space-y-4">
              {/* Score Card */}
              <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
                <div className="flex items-center justify-between">
                  <div>
                    <div className="text-xs font-bold uppercase tracking-wider text-slate-500">
                      Điểm an toàn hợp đồng
                    </div>
                    <div className="text-3xl font-extrabold mt-1 text-slate-900">
                      {result.safety_score}
                      <span className="text-base font-medium text-slate-400"> / 100</span>
                    </div>
                  </div>
                  <div
                    className={`px-3 py-1.5 rounded-full text-xs font-bold flex items-center gap-1.5 ${
                      result.safety_score >= 85
                        ? 'bg-emerald-100 text-emerald-800'
                        : result.safety_score >= 60
                          ? 'bg-amber-100 text-amber-800'
                          : 'bg-red-100 text-red-800'
                    }`}
                  >
                    {result.safety_score >= 85 ? (
                      <ShieldCheck className="w-4 h-4" />
                    ) : (
                      <AlertTriangle className="w-4 h-4" />
                    )}
                    {result.risk_level}
                  </div>
                </div>
                <div className="grid grid-cols-3 gap-2 mt-3 text-center text-xs">
                  <div className="p-2 rounded-lg bg-red-50 text-red-800 font-bold">
                    {result.danger_count} Trái luật
                  </div>
                  <div className="p-2 rounded-lg bg-amber-50 text-amber-800 font-bold">
                    {result.warning_count} Bất lợi
                  </div>
                  <div className="p-2 rounded-lg bg-emerald-50 text-emerald-800 font-bold">
                    {result.safe_count} An toàn
                  </div>
                </div>
              </div>

              {/* Violation Details */}
              <div className="space-y-3 max-h-[54vh] overflow-y-auto pr-1">
                {issueClauses.length === 0 ? (
                  <div className="bg-emerald-50 border border-emerald-200 rounded-xl p-4 text-sm text-emerald-800 flex items-center gap-2">
                    <CheckCircle2 className="w-5 h-5 shrink-0" />
                    Không phát hiện điều khoản vi phạm rõ rệt trong các đoạn hợp đồng đã quét.
                  </div>
                ) : (
                  issueClauses.map((ic) => (
                    <div
                      key={ic.id}
                      onClick={() => setSelectedClauseId(ic.id)}
                      className={`bg-white rounded-xl border p-4 shadow-sm space-y-2.5 cursor-pointer transition ${
                        selectedClauseId === ic.id ? 'border-blue-500 ring-1 ring-blue-500' : 'border-slate-200'
                      }`}
                    >
                      <div className="font-bold text-sm text-red-800">{ic.issue_title}</div>
                      <p className="text-xs text-slate-700 leading-relaxed">{ic.explanation}</p>
                      {ic.suggested_rewrite && (
                        <div className="p-2.5 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-emerald-950">
                          <div className="font-semibold text-emerald-800 mb-1">Gợi ý viết lại đúng luật:</div>
                          <div>“{ic.suggested_rewrite}”</div>
                        </div>
                      )}
                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        {ic.document_id && ic.dieu_so && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation()
                              setPdfModal({ docId: ic.document_id!, dieuSo: ic.dieu_so! })
                            }}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-amber-400 hover:bg-amber-500 text-slate-900 text-xs font-semibold"
                          >
                            <BookOpen className="w-3.5 h-3.5" />
                            Mở PDF Điều {ic.dieu_so} ({ic.so_hieu})
                          </button>
                        )}
                        {ic.suggested_rewrite && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation()
                              copyRewrite(ic.id, ic.suggested_rewrite!)
                            }}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-medium"
                          >
                            <Copy className="w-3.5 h-3.5" />
                            {copiedId === ic.id ? 'Đã chép!' : 'Chép câu sửa'}
                          </button>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        )}
      </main>

      <LegalFormModal open={showFormModal} onClose={() => setShowFormModal(false)} />
      {pdfModal && (
        <LegalDocumentViewerModal
          documentId={pdfModal.docId}
          articles={[pdfModal.dieuSo]}
          initialArticle={pdfModal.dieuSo}
          onClose={() => setPdfModal(null)}
        />
      )}
    </div>
  )
}
