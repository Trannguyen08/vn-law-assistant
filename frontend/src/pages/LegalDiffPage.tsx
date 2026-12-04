import { ArrowRight, FileDiff, Filter, Loader2, Sparkles } from 'lucide-react'
import { useEffect, useState } from 'react'
import LegalFormModal from '../components/LegalFormModal'
import PublicNavBar from '../components/PublicNavBar'

interface DocLite {
  id: number
  so_hieu?: string
  ten: string
  loai_van_ban?: string
  total_articles?: number
}

interface DiffPair {
  label: string
  relation: string
  old_doc: DocLite
  new_doc: DocLite
}

interface DiffSeg {
  type: 'equal' | 'delete' | 'insert'
  text: string
}

interface DiffItem {
  article_no: string
  status: 'added' | 'removed' | 'modified' | 'unchanged'
  similarity: number
  old_heading?: string | null
  new_heading?: string | null
  left_segments: DiffSeg[]
  right_segments: DiffSeg[]
  numeric_changes: { old: string; new: string }[]
}

interface DiffResponse {
  old_doc: DocLite & { ngay_hieu_luc?: string; tinh_trang_hieu_luc?: string }
  new_doc: DocLite & { ngay_hieu_luc?: string; tinh_trang_hieu_luc?: string }
  summary: {
    total_articles_compared: number
    added: number
    removed: number
    modified: number
    unchanged: number
    highlights: string[]
  }
  items: DiffItem[]
}

export default function LegalDiffPage() {
  const [pairs, setPairs] = useState<DiffPair[]>([])
  const [docsPool, setDocsPool] = useState<DocLite[]>([])
  const [oldDocId, setOldDocId] = useState<number | ''>('')
  const [newDocId, setNewDocId] = useState<number | ''>('')
  const [onlyChanged, setOnlyChanged] = useState(true)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [diffResult, setDiffResult] = useState<DiffResponse | null>(null)
  const [showFormModal, setShowFormModal] = useState(false)

  useEffect(() => {
    fetch('/api/tools/diff/pairs?limit=12')
      .then((r) => r.json())
      .then((d) => {
        const list: DiffPair[] = d.pairs || []
        setPairs(list)
        if (list.length > 0) {
          setOldDocId(list[0].old_doc.id)
          setNewDocId(list[0].new_doc.id)
        }
      })
      .catch(() => {})

    fetch('/api/tools/documents/search?limit=50')
      .then((r) => r.json())
      .then((d) => setDocsPool(d.documents || []))
      .catch(() => {})
  }, [])

  const runCompare = async (oid?: number, nid?: number, changedFlag?: boolean) => {
    const o = oid ?? oldDocId
    const n = nid ?? newDocId
    if (!o || !n) return
    setLoading(true)
    setError('')
    try {
      const resp = await fetch('/api/tools/diff', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          old_doc_id: Number(o),
          new_doc_id: Number(n),
          only_changed: changedFlag ?? onlyChanged,
        }),
      })
      if (!resp.ok) {
        const ed = await resp.json().catch(() => ({}))
        throw new Error(ed.detail || 'Không thể so sánh 2 văn bản này.')
      }
      const data: DiffResponse = await resp.json()
      setDiffResult(data)
    } catch (err: any) {
      setError(err.message || 'Lỗi so sánh văn bản')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col">
      <PublicNavBar onOpenFormModal={() => setShowFormModal(true)} />

      <main className="max-w-7xl w-full mx-auto px-4 sm:px-6 py-6 space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
              <FileDiff className="w-6 h-6 text-blue-600" />
              So sánh Luật Cũ vs Luật Mới / Dự thảo (Legal Diff)
            </h1>
            <p className="text-sm text-slate-600 mt-1">
              Đối chiếu từng Điều luật kiểu GitHub Diff: tô đỏ nội dung bị bỏ, tô xanh nội dung mới thêm, nổi bật thay đổi mức phạt & thời hạn.
            </p>
          </div>
        </div>

        {/* Gợi ý cặp so sánh 1-click */}
        {pairs.length > 0 && (
          <div className="bg-white rounded-xl border border-slate-200 p-4 space-y-2.5">
            <div className="text-xs font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
              <Sparkles className="w-3.5 h-3.5 text-amber-500" />
              Cặp văn bản thay thế / sửa đổi nổi bật (bấm để so sánh ngay)
            </div>
            <div className="flex flex-wrap gap-2">
              {pairs.slice(0, 8).map((p, idx) => (
                <button
                  key={idx}
                  type="button"
                  onClick={() => {
                    setOldDocId(p.old_doc.id)
                    setNewDocId(p.new_doc.id)
                    runCompare(p.old_doc.id, p.new_doc.id)
                  }}
                  className="text-xs px-3 py-1.5 rounded-lg border border-blue-200 bg-blue-50 hover:bg-blue-100 text-blue-800 font-medium transition"
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Bộ chọn 2 văn bản bất kỳ */}
        <div className="bg-white rounded-xl border border-slate-200 p-4 grid grid-cols-1 md:grid-cols-12 gap-3 items-end">
          <div className="md:col-span-4">
            <label className="block text-xs font-semibold text-slate-700 mb-1">Văn bản CŨ (Bản gốc / Trước sửa đổi)</label>
            <select
              value={oldDocId}
              onChange={(e) => setOldDocId(e.target.value ? Number(e.target.value) : '')}
              className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white"
            >
              <option value="">-- Chọn văn bản cũ --</option>
              {pairs.map((p) => (
                <option key={`po-${p.old_doc.id}`} value={p.old_doc.id}>
                  [{p.old_doc.so_hieu || p.old_doc.id}] {p.old_doc.ten.slice(0, 65)}
                </option>
              ))}
              {docsPool.map((d) => (
                <option key={`do-${d.id}`} value={d.id}>
                  [{d.so_hieu || d.id}] {d.ten.slice(0, 65)}
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-4">
            <label className="block text-xs font-semibold text-slate-700 mb-1">Văn bản MỚI (Bản thay thế / Dự thảo)</label>
            <select
              value={newDocId}
              onChange={(e) => setNewDocId(e.target.value ? Number(e.target.value) : '')}
              className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white"
            >
              <option value="">-- Chọn văn bản mới --</option>
              {pairs.map((p) => (
                <option key={`pn-${p.new_doc.id}`} value={p.new_doc.id}>
                  [{p.new_doc.so_hieu || p.new_doc.id}] {p.new_doc.ten.slice(0, 65)}
                </option>
              ))}
              {docsPool.map((d) => (
                <option key={`dn-${d.id}`} value={d.id}>
                  [{d.so_hieu || d.id}] {d.ten.slice(0, 65)}
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-2 flex items-center gap-2 pb-2">
            <input
              id="onlyChangedChk"
              type="checkbox"
              checked={onlyChanged}
              onChange={(e) => setOnlyChanged(e.target.checked)}
              className="rounded border-slate-300"
            />
            <label htmlFor="onlyChangedChk" className="text-xs font-medium text-slate-700 flex items-center gap-1">
              <Filter className="w-3.5 h-3.5" /> Chỉ Điều thay đổi
            </label>
          </div>

          <div className="md:col-span-2">
            <button
              type="button"
              onClick={() => runCompare()}
              disabled={loading || !oldDocId || !newDocId}
              className="w-full inline-flex items-center justify-center gap-2 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold disabled:opacity-50"
            >
              {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <ArrowRight className="w-4 h-4" />}
              So sánh ngay
            </button>
          </div>
        </div>

        {error && (
          <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-sm">{error}</div>
        )}

        {/* Kết quả Diff */}
        {diffResult && (
          <div className="space-y-4">
            {/* Summary Cards */}
            <div className="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-sm font-bold text-slate-900">
                  {diffResult.old_doc.so_hieu} → {diffResult.new_doc.so_hieu}
                </div>
                <div className="flex flex-wrap gap-2 text-xs font-semibold">
                  <span className="px-2.5 py-1 rounded-full bg-amber-100 text-amber-800">
                    ~ {diffResult.summary.modified} Điều sửa đổi
                  </span>
                  <span className="px-2.5 py-1 rounded-full bg-emerald-100 text-emerald-800">
                    + {diffResult.summary.added} Điều thêm mới
                  </span>
                  <span className="px-2.5 py-1 rounded-full bg-red-100 text-red-800">
                    - {diffResult.summary.removed} Điều bãi bỏ
                  </span>
                  <span className="px-2.5 py-1 rounded-full bg-slate-100 text-slate-700">
                    = {diffResult.summary.unchanged} Giữ nguyên
                  </span>
                </div>
              </div>
              <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 text-xs text-amber-950 space-y-1">
                <div className="font-bold uppercase tracking-wide text-amber-800">Điểm thay đổi đáng chú ý:</div>
                {diffResult.summary.highlights.map((h, i) => (
                  <div key={i}>• {h}</div>
                ))}
              </div>
            </div>

            {/* Side-by-side article diff list */}
            <div className="space-y-3">
              {diffResult.items.map((item) => (
                <div key={item.article_no} className="bg-white rounded-xl border border-slate-200 overflow-hidden shadow-sm">
                  <div className="px-4 py-2.5 bg-slate-100 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
                    <div className="font-bold text-sm text-slate-900">
                      Điều {item.article_no}
                      {item.new_heading && (
                        <span className="font-normal text-slate-600 ml-2 text-xs">{item.new_heading}</span>
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      {item.numeric_changes.slice(0, 2).map((nc, idx) => (
                        <span
                          key={idx}
                          className="text-[11px] font-semibold px-2 py-0.5 rounded bg-amber-100 text-amber-900 border border-amber-300"
                        >
                          {nc.old} → {nc.new}
                        </span>
                      ))}
                      <span
                        className={`text-[11px] font-bold uppercase px-2 py-0.5 rounded ${
                          item.status === 'added'
                            ? 'bg-emerald-100 text-emerald-800'
                            : item.status === 'removed'
                              ? 'bg-red-100 text-red-800'
                              : item.status === 'modified'
                                ? 'bg-amber-100 text-amber-800'
                                : 'bg-slate-200 text-slate-700'
                        }`}
                      >
                        {item.status === 'added'
                          ? 'Thêm mới'
                          : item.status === 'removed'
                            ? 'Bãi bỏ'
                            : item.status === 'modified'
                              ? 'Sửa đổi'
                              : 'Giữ nguyên'}
                      </span>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-slate-200 text-xs leading-relaxed">
                    {/* Cột trái: Bản cũ */}
                    <div className="p-3.5 bg-red-50/20 whitespace-pre-wrap">
                      <div className="text-[10px] font-bold uppercase text-red-700 mb-1.5">
                        Bản cũ ({diffResult.old_doc.so_hieu})
                      </div>
                      {item.left_segments.length === 0 ? (
                        <span className="italic text-slate-400">(Không có trong văn bản cũ)</span>
                      ) : (
                        item.left_segments.map((seg, i) => (
                          <span
                            key={i}
                            className={
                              seg.type === 'delete'
                                ? 'bg-red-200/80 text-red-950 line-through px-0.5 rounded'
                                : 'text-slate-800'
                            }
                          >
                            {seg.text}
                          </span>
                        ))
                      )}
                    </div>

                    {/* Cột phải: Bản mới */}
                    <div className="p-3.5 bg-emerald-50/20 whitespace-pre-wrap">
                      <div className="text-[10px] font-bold uppercase text-emerald-700 mb-1.5">
                        Bản mới ({diffResult.new_doc.so_hieu})
                      </div>
                      {item.right_segments.length === 0 ? (
                        <span className="italic text-slate-400">(Đã bãi bỏ trong văn bản mới)</span>
                      ) : (
                        item.right_segments.map((seg, i) => (
                          <span
                            key={i}
                            className={
                              seg.type === 'insert'
                                ? 'bg-emerald-200/80 text-emerald-950 font-medium px-0.5 rounded'
                                : 'text-slate-800'
                            }
                          >
                            {seg.text}
                          </span>
                        ))
                      )}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </main>

      <LegalFormModal open={showFormModal} onClose={() => setShowFormModal(false)} />
    </div>
  )
}
