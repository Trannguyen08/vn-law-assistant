import { ArrowRight, Database, FileUp, Filter, Loader2, RefreshCw, Search, Sparkles } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import LegalFormModal from '../components/LegalFormModal'
import PublicLayout from '../components/PublicLayout'

interface DocLite {
  id: number
  so_hieu?: string
  ten: string
  loai_van_ban?: string
  total_articles?: number
  match_reason?: string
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
  const [mode, setMode] = useState<'database' | 'upload'>('database')
  const [pairs, setPairs] = useState<DiffPair[]>([])
  const [oldDocs, setOldDocs] = useState<DocLite[]>([])
  const [newDocs, setNewDocs] = useState<DocLite[]>([])
  const [compatibleDocs, setCompatibleDocs] = useState<DocLite[]>([])
  const [loadingCompatible, setLoadingCompatible] = useState(false)
  const [oldSearch, setOldSearch] = useState('')
  const [newSearch, setNewSearch] = useState('')
  const [oldDocId, setOldDocId] = useState<number | ''>('')
  const [newDocId, setNewDocId] = useState<number | ''>('')
  const [loadingInit, setLoadingInit] = useState(true)

  // Mode 2: Upload 2 files or paste 2 texts
  const [oldFile, setOldFile] = useState<File | null>(null)
  const [newFile, setNewFile] = useState<File | null>(null)
  const [oldPaste, setOldPaste] = useState('')
  const [newPaste, setNewPaste] = useState('')

  const [onlyChanged, setOnlyChanged] = useState(true)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [diffResult, setDiffResult] = useState<DiffResponse | null>(null)
  const [showFormModal, setShowFormModal] = useState(false)

  const loadInitialData = useCallback(async () => {
    setLoadingInit(true)
    setError('')
    try {
      const [pResp, dResp] = await Promise.all([
        fetch('/api/tools/diff/pairs?limit=12'),
        fetch('/api/tools/documents/search?limit=100'),
      ])
      if (pResp.ok) {
        const pd = await pResp.json()
        const list: DiffPair[] = pd.pairs || []
        setPairs(list)
        if (list.length > 0) {
          setOldDocId((prev) => prev || list[0].old_doc.id)
          setNewDocId((prev) => prev || list[0].new_doc.id)
        }
      }
      if (dResp.ok) {
        const dd = await dResp.json()
        const docs: DocLite[] = dd.documents || []
        setOldDocs(docs)
        setNewDocs(docs)
      }
    } catch {
      setError('Không thể kết nối máy chủ để tải danh sách văn bản. Bấm "Tải lại danh sách" để thử lại.')
    } finally {
      setLoadingInit(false)
    }
  }, [])

  useEffect(() => {
    loadInitialData()
  }, [loadInitialData])

  // Tìm kiếm trực tiếp trên 1.860 văn bản khi gõ ô tìm kiếm Văn bản CŨ
  useEffect(() => {
    const t = setTimeout(() => {
      fetch(`/api/tools/documents/search?q=${encodeURIComponent(oldSearch.trim())}&limit=100`)
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => {
          if (d?.documents) setOldDocs(d.documents)
        })
        .catch(() => {})
    }, 250)
    return () => clearTimeout(t)
  }, [oldSearch])

  // Tự động fill ĐÚNG văn bản MỚI thay thế / sửa đổi trực tiếp văn bản CŨ!
  useEffect(() => {
    if (!oldDocId) {
      setCompatibleDocs([])
      return
    }
    setLoadingCompatible(true)
    fetch(`/api/tools/diff/candidates?old_doc_id=${oldDocId}&limit=10`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        const cands: DocLite[] = d?.candidates || []
        setCompatibleDocs(cands)
        if (cands.length > 0) {
          setNewDocId(cands[0].id)
        } else {
          setNewDocId('')
        }
      })
      .catch(() => {
        setCompatibleDocs([])
        setNewDocId('')
      })
      .finally(() => setLoadingCompatible(false))
  }, [oldDocId])

  // Tìm kiếm trực tiếp trên 1.860 văn bản khi gõ ô tìm kiếm Văn bản MỚI
  useEffect(() => {
    if (!newSearch.trim()) return
    const t = setTimeout(() => {
      fetch(`/api/tools/documents/search?q=${encodeURIComponent(newSearch.trim())}&limit=100`)
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => {
          if (d?.documents) setNewDocs(d.documents)
        })
        .catch(() => {})
    }, 250)
    return () => clearTimeout(t)
  }, [newSearch])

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
      setDiffResult(await resp.json())
    } catch (err: any) {
      setError(err.message || 'Lỗi so sánh văn bản')
    } finally {
      setLoading(false)
    }
  }

  const runCustomCompare = async () => {
    if (!oldFile && oldPaste.trim().length < 10) {
      setError('Vui lòng tải file CŨ (PDF/DOCX/TXT) hoặc dán nội dung bản CŨ.')
      return
    }
    if (!newFile && newPaste.trim().length < 10) {
      setError('Vui lòng tải file MỚI (PDF/DOCX/TXT) hoặc dán nội dung bản MỚI.')
      return
    }
    setLoading(true)
    setError('')
    try {
      const fd = new FormData()
      if (oldFile) fd.append('old_file', oldFile)
      else fd.append('old_text', oldPaste)
      if (newFile) fd.append('new_file', newFile)
      else fd.append('new_text', newPaste)
      fd.append('old_title', oldFile?.name || 'Bản Cũ (tự nhập)')
      fd.append('new_title', newFile?.name || 'Bản Mới (tự nhập)')
      fd.append('only_changed', String(onlyChanged))

      const resp = await fetch('/api/tools/diff/upload', { method: 'POST', body: fd })
      if (!resp.ok) {
        const ed = await resp.json().catch(() => ({}))
        throw new Error(ed.detail || 'Không thể so sánh 2 tài liệu tải lên.')
      }
      setDiffResult(await resp.json())
    } catch (err: any) {
      setError(err.message || 'Lỗi so sánh tài liệu tải lên')
    } finally {
      setLoading(false)
    }
  }

  // Hợp nhất danh sách option không trùng ID
  const mergeUnique = (primary: DocLite[], extra: DocLite[]) => {
    const map = new Map<number, DocLite>()
    for (const d of [...primary, ...extra]) {
      if (d?.id && !map.has(d.id)) map.set(d.id, d)
    }
    return Array.from(map.values())
  }
  const oldOptions = mergeUnique(
    pairs.map((p) => p.old_doc),
    oldDocs,
  )
  // Khi đã chọn Văn bản CŨ và chưa gõ tìm thủ công -> CHỈ hiện đúng bản thay thế/sửa đổi trực tiếp (không hiện 35 cái lan man!)
  const newOptions = newSearch.trim()
    ? mergeUnique(compatibleDocs, newDocs)
    : compatibleDocs

  return (
    <PublicLayout
      title="So sánh Luật Cũ vs Luật Mới / Dự thảo (Legal Diff)"
      subtitle="Tự động điền văn bản mới thay thế/sửa đổi trực tiếp • Đối chiếu từng Điều kiểu GitHub Diff"
      onOpenFormModal={() => setShowFormModal(true)}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-xl bg-white border border-slate-200 p-1 shadow-sm">
            <button
              type="button"
              onClick={() => setMode('database')}
              className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs sm:text-sm font-semibold transition ${
                mode === 'database' ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100'
              }`}
            >
              <Database className="w-4 h-4" />
              Chọn từ CSDL (1.860 văn bản)
            </button>
            <button
              type="button"
              onClick={() => setMode('upload')}
              className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs sm:text-sm font-semibold transition ${
                mode === 'upload' ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100'
              }`}
            >
              <FileUp className="w-4 h-4" />
              Tải lên 2 file / Dán văn bản
            </button>
          </div>
        </div>

        {mode === 'database' ? (
          <>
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

            {/* Bộ chọn + tìm kiếm trong 1.860 văn bản */}
            <div className="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-600">
                  {loadingInit
                    ? 'Đang nạp danh sách văn bản từ CSDL...'
                    : `Đang hiển thị ${oldOptions.length} lựa chọn (gõ từ khóa để tìm trong toàn bộ 1.860 văn bản)`}
                </span>
                {oldOptions.length === 0 && !loadingInit && (
                  <button
                    type="button"
                    onClick={loadInitialData}
                    className="inline-flex items-center gap-1 text-xs font-semibold text-blue-600 hover:underline"
                  >
                    <RefreshCw className="w-3.5 h-3.5" /> Tải lại danh sách
                  </button>
                )}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-12 gap-3 items-end">
                <div className="md:col-span-4 space-y-1.5">
                  <label className="block text-xs font-semibold text-slate-700">
                    Văn bản CŨ (Bản gốc / Trước sửa đổi)
                  </label>
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
                    <input
                      type="text"
                      value={oldSearch}
                      onChange={(e) => setOldSearch(e.target.value)}
                      placeholder="Gõ tên luật hoặc số hiệu (vd: 100/2019)..."
                      className="w-full pl-8 pr-2.5 py-1.5 border border-slate-200 rounded-lg text-xs bg-slate-50 focus:bg-white"
                    />
                  </div>
                  <select
                    value={oldDocId}
                    onChange={(e) => setOldDocId(e.target.value ? Number(e.target.value) : '')}
                    className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white"
                  >
                    <option value="">-- Chọn văn bản cũ ({oldOptions.length} văn bản) --</option>
                    {oldOptions.map((d) => (
                      <option key={`old-${d.id}`} value={d.id}>
                        [{d.so_hieu || d.id}] {d.ten.slice(0, 75)}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="md:col-span-4 space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <label className="block text-xs font-semibold text-slate-700">
                      Văn bản MỚI (Tự động điền bản thay thế / sửa đổi)
                    </label>
                    {oldDocId && !newSearch.trim() && (
                      <span
                        className={`text-[10px] font-semibold px-1.5 py-0.5 rounded ${
                          compatibleDocs.length > 0
                            ? 'bg-emerald-100 text-emerald-800'
                            : 'bg-slate-100 text-slate-600'
                        }`}
                      >
                        {loadingCompatible
                          ? 'Đang tìm...'
                          : compatibleDocs.length > 0
                            ? `Tự fill ${compatibleDocs.length} bản thay thế/sửa đổi`
                            : 'Chưa có bản thay thế mới hơn'}
                      </span>
                    )}
                  </div>
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
                    <input
                      type="text"
                      value={newSearch}
                      onChange={(e) => setNewSearch(e.target.value)}
                      placeholder="Hoặc gõ số hiệu để chọn văn bản bất kỳ..."
                      className="w-full pl-8 pr-2.5 py-1.5 border border-slate-200 rounded-lg text-xs bg-slate-50 focus:bg-white"
                    />
                  </div>
                  <select
                    value={newDocId}
                    onChange={(e) => setNewDocId(e.target.value ? Number(e.target.value) : '')}
                    className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white"
                  >
                    <option value="">
                      {newOptions.length > 0
                        ? `-- Chọn bản thay thế (${newOptions.length}) --`
                        : '-- Chưa có bản thay thế trực tiếp (gõ tìm hoặc tải file) --'}
                    </option>
                    {newOptions.map((d) => (
                      <option key={`new-${d.id}`} value={d.id}>
                        [{d.so_hieu || d.id}] {d.ten.slice(0, 62)}
                        {d.match_reason ? ` — (${d.match_reason})` : ''}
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
            </div>
          </>
        ) : (
          /* Mode 2: User tự upload 2 file hoặc dán 2 văn bản */
          <div className="bg-white rounded-xl border border-slate-200 p-4 space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <label className="text-xs font-bold text-red-700 uppercase">Bản CŨ (Tải file PDF/DOCX/TXT hoặc dán)</label>
                  <label className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-red-50 border border-red-200 text-red-700 text-xs font-semibold cursor-pointer hover:bg-red-100">
                    <FileUp className="w-3.5 h-3.5" />
                    {oldFile ? oldFile.name.slice(0, 24) : 'Chọn file CŨ'}
                    <input
                      type="file"
                      accept=".pdf,.docx,.txt,.png,.jpg,.jpeg"
                      onChange={(e) => setOldFile(e.target.files?.[0] || null)}
                      className="hidden"
                    />
                  </label>
                </div>
                <textarea
                  rows={6}
                  value={oldPaste}
                  onChange={(e) => {
                    setOldPaste(e.target.value)
                    if (oldFile) setOldFile(null)
                  }}
                  placeholder="Hoặc dán trực tiếp nội dung văn bản/hợp đồng bản CŨ tại đây..."
                  className="w-full border border-slate-300 rounded-lg p-2.5 text-xs font-mono"
                />
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <label className="text-xs font-bold text-emerald-700 uppercase">Bản MỚI (Tải file PDF/DOCX/TXT hoặc dán)</label>
                  <label className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-700 text-xs font-semibold cursor-pointer hover:bg-emerald-100">
                    <FileUp className="w-3.5 h-3.5" />
                    {newFile ? newFile.name.slice(0, 24) : 'Chọn file MỚI'}
                    <input
                      type="file"
                      accept=".pdf,.docx,.txt,.png,.jpg,.jpeg"
                      onChange={(e) => setNewFile(e.target.files?.[0] || null)}
                      className="hidden"
                    />
                  </label>
                </div>
                <textarea
                  rows={6}
                  value={newPaste}
                  onChange={(e) => {
                    setNewPaste(e.target.value)
                    if (newFile) setNewFile(null)
                  }}
                  placeholder="Hoặc dán trực tiếp nội dung văn bản/hợp đồng bản MỚI tại đây..."
                  className="w-full border border-slate-300 rounded-lg p-2.5 text-xs font-mono"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-200">
              <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
                <input
                  type="checkbox"
                  checked={onlyChanged}
                  onChange={(e) => setOnlyChanged(e.target.checked)}
                  className="rounded border-slate-300"
                />
                Chỉ hiển thị các Điều/Đoạn có thay đổi
              </label>
              <button
                type="button"
                onClick={runCustomCompare}
                disabled={loading}
                className="inline-flex items-center gap-2 px-5 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold disabled:opacity-50"
              >
                {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <ArrowRight className="w-4 h-4" />}
                So sánh 2 tài liệu
              </button>
            </div>
          </div>
        )}

        {error && (
          <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-sm">{error}</div>
        )}

        {/* Kết quả Diff */}
        {diffResult && (
          <div className="space-y-4">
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
      <LegalFormModal open={showFormModal} onClose={() => setShowFormModal(false)} />
    </PublicLayout>
  )
}
