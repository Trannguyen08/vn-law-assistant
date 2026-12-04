import { useRef, useState } from 'react'
import { Loader2, Paperclip } from 'lucide-react'
import { authFetch } from '../api/auth'

interface Props {
  disabled?: boolean
  onAnalyzed: (prompt: string, info: { filename: string; piiTypes: string[]; docTypeHint: string }) => void
  onError: (msg: string) => void
}

const MAX_BYTES = 5 * 1024 * 1024

export default function FileAnalyzeButton({ disabled, onAnalyzed, onError }: Props) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [uploading, setUploading] = useState(false)

  const handleChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return

    if (file.size > MAX_BYTES) {
      onError('Tệp vượt quá giới hạn 5MB. Vui lòng chọn tệp nhỏ hơn.')
      return
    }

    setUploading(true)
    try {
      const form = new FormData()
      form.append('file', file)
      form.append(
        'question',
        'Hãy rà soát các điều khoản quan trọng, điều khoản bất lợi hoặc có dấu hiệu trái luật trong tài liệu này so với pháp luật hiện hành.',
      )
      const resp = await authFetch('/api/chat/analyze-file', {
        method: 'POST',
        body: form,
      })
      const data = await resp.json().catch(() => ({}))
      if (!resp.ok) {
        throw new Error(data.detail || `Không thể phân tích tệp (HTTP ${resp.status}).`)
      }
      onAnalyzed(data.suggested_prompt, {
        filename: data.filename || file.name,
        piiTypes: data.pii_redacted_types || [],
        docTypeHint: data.doc_type_hint || 'Tài liệu',
      })
    } catch (err: any) {
      onError(err?.message || 'Lỗi khi tải lên và phân tích tệp.')
    } finally {
      setUploading(false)
    }
  }

  return (
    <>
      <input
        ref={inputRef}
        type="file"
        accept=".pdf,.docx,.png,.jpg,.jpeg,.webp"
        className="hidden"
        onChange={handleChange}
      />
      <button
        type="button"
        disabled={disabled || uploading}
        onClick={() => inputRef.current?.click()}
        title="Tải lên Hợp đồng / Biên bản (PDF, DOCX, Ảnh <= 5MB) để đối chiếu luật"
        className="p-2.5 rounded-xl text-slate-500 hover:text-blue-700 hover:bg-blue-50 disabled:opacity-50 transition shrink-0"
      >
        {uploading ? <Loader2 className="w-4 h-4 animate-spin text-blue-700" /> : <Paperclip className="w-4 h-4" />}
      </button>
    </>
  )
}
