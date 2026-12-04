import { Download, FileSignature, Loader2, X } from 'lucide-react'
import { useEffect, useState } from 'react'

interface FormBasisItem {
  citation: string
  content?: string
}

interface FormTemplate {
  id: string
  title: string
  short_name: string
  domain: string
  default_recipient: string
  default_legal_basis: (string | FormBasisItem)[]
  default_requests: string[]
}

interface LegalFormModalProps {
  open: boolean
  onClose: () => void
  initialTemplateId?: string
  initialIncident?: string
  verifiedCitations?: (string | FormBasisItem)[]
}

export default function LegalFormModal({
  open,
  onClose,
  initialTemplateId,
  initialIncident = '',
  verifiedCitations = [],
}: LegalFormModalProps) {
  const [templates, setTemplates] = useState<FormTemplate[]>([])
  const [templateId, setTemplateId] = useState(initialTemplateId || 'khieu_nai_duoi_viec')
  const [senderName, setSenderName] = useState('')
  const [senderIdNumber, setSenderIdNumber] = useState('')
  const [senderAddress, setSenderAddress] = useState('')
  const [senderPhone, setSenderPhone] = useState('')
  const [location, setLocation] = useState('TP. Hồ Chí Minh')
  const [recipient, setRecipient] = useState('')
  const [incidentSummary, setIncidentSummary] = useState(initialIncident)
  const [generating, setGenerating] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!open) return
    fetch('/api/tools/forms/templates')
      .then((r) => r.json())
      .then((d) => {
        const list: FormTemplate[] = d.templates || []
        setTemplates(list)
        const targetId = initialTemplateId || list[0]?.id || 'khieu_nai_duoi_viec'
        setTemplateId(targetId)
        const found = list.find((t) => t.id === targetId)
        if (found) setRecipient(found.default_recipient)
      })
      .catch(() => setError('Không tải được danh sách mẫu đơn.'))
  }, [open, initialTemplateId])

  useEffect(() => {
    if (initialIncident) setIncidentSummary(initialIncident)
  }, [initialIncident])

  if (!open) return null

  const activeTpl = templates.find((t) => t.id === templateId)

  const handleTemplateChange = (newId: string) => {
    setTemplateId(newId)
    const found = templates.find((t) => t.id === newId)
    if (found) setRecipient(found.default_recipient)
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!senderName.trim()) {
      setError('Vui lòng nhập Họ và tên người làm đơn.')
      return
    }
    setError('')
    setGenerating(true)
    try {
      const resp = await fetch('/api/tools/forms/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          template_id: templateId,
          sender_name: senderName.trim(),
          sender_id_number: senderIdNumber.trim(),
          sender_address: senderAddress.trim(),
          sender_phone: senderPhone.trim(),
          recipient: recipient.trim(),
          location: location.trim(),
          incident_summary: incidentSummary.trim(),
          verified_citations: verifiedCitations,
        }),
      })
      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}))
        throw new Error(errData.detail || 'Không thể tạo file đơn .DOCX')
      }
      const blob = await resp.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `${templateId}.docx`
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
    } catch (err: any) {
      setError(err.message || 'Lỗi tạo file Word')
    } finally {
      setGenerating(false)
    }
  }

  return (
    <div className="fixed inset-0 bg-slate-900/70 backdrop-blur-sm z-50 flex items-center justify-center p-3">
      <div className="bg-white rounded-2xl w-full max-w-2xl max-h-[92vh] overflow-hidden shadow-2xl border border-slate-200 flex flex-col">
        <div className="bg-slate-900 text-white px-5 py-3.5 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-emerald-600 flex items-center justify-center">
              <FileSignature className="w-4 h-4 text-white" />
            </div>
            <div>
              <h3 className="font-bold text-sm sm:text-base">Tạo Đơn từ Pháp lý chuẩn .DOCX</h3>
              <p className="text-[11px] text-slate-300">
                Định dạng chuẩn Nghị định 30/2020/NĐ-CP • Tự động chèn căn cứ luật xác thực
              </p>
            </div>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg text-slate-300 hover:text-white hover:bg-white/10">
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 overflow-y-auto space-y-4">
          {error && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-red-700 text-xs font-medium">
              {error}
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Chọn mẫu đơn pháp lý</label>
            <select
              value={templateId}
              onChange={(e) => handleTemplateChange(e.target.value)}
              className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white"
            >
              {templates.map((t) => (
                <option key={t.id} value={t.id}>
                  [{t.domain}] {t.short_name}
                </option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Họ và tên người làm đơn *</label>
              <input
                type="text"
                required
                value={senderName}
                onChange={(e) => setSenderName(e.target.value)}
                placeholder="Nguyễn Văn A"
                className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Số CCCD / CMND</label>
              <input
                type="text"
                value={senderIdNumber}
                onChange={(e) => setSenderIdNumber(e.target.value)}
                placeholder="079095001234"
                className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Số điện thoại</label>
              <input
                type="text"
                value={senderPhone}
                onChange={(e) => setSenderPhone(e.target.value)}
                placeholder="0901234567"
                className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Địa danh lập đơn</label>
              <input
                type="text"
                value={location}
                onChange={(e) => setLocation(e.target.value)}
                placeholder="TP. Hồ Chí Minh / Hà Nội"
                className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Địa chỉ liên hệ</label>
            <input
              type="text"
              value={senderAddress}
              onChange={(e) => setSenderAddress(e.target.value)}
              placeholder="Số nhà, đường, phường/xã, quận/huyện, tỉnh/thành phố"
              className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Kính gửi (Cơ quan / Tổ chức tiếp nhận)</label>
            <input
              type="text"
              value={recipient}
              onChange={(e) => setRecipient(e.target.value)}
              className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Tóm tắt nội dung sự việc</label>
            <textarea
              rows={3}
              value={incidentSummary}
              onChange={(e) => setIncidentSummary(e.target.value)}
              placeholder="Mô tả ngắn gọn thời điểm, diễn biến vụ việc và quyền lợi bị ảnh hưởng..."
              className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
            />
          </div>

          {activeTpl && (
            <div className="p-3 rounded-xl bg-blue-50 border border-blue-200 text-xs text-blue-900 space-y-1.5">
              <div className="font-semibold">Căn cứ pháp lý (kèm nội dung quy định) sẽ tự động chèn vào đơn:</div>
              {activeTpl.default_legal_basis.slice(0, 3).map((b, idx) => {
                const title = typeof b === 'string' ? b : b.citation
                const body = typeof b === 'string' ? '' : b.content || ''
                return (
                  <div key={idx} className="leading-relaxed">
                    <span className="font-semibold">• {title}</span>
                    {body && <span className="text-blue-800/90">: {body.slice(0, 150)}...</span>}
                  </div>
                )
              })}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-200">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-lg border border-slate-300 text-slate-700 text-sm font-medium hover:bg-slate-50"
            >
              Đóng
            </button>
            <button
              type="submit"
              disabled={generating}
              className="inline-flex items-center gap-2 px-5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold disabled:opacity-50"
            >
              {generating ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
              Tải đơn Word (.DOCX)
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
