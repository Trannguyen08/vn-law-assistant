import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  AlertCircle,
  CheckCircle2,
  Download,
  ExternalLink,
  FileText,
  Plus,
  Tag,
  Trash2,
} from 'lucide-react'
import { apiFetch, downloadExportFile } from '../api/client'

export default function DataPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const [docs, setDocs] = useState<any[]>([])
  const [selectedDocIds, setSelectedDocIds] = useState<number[]>([])
  const [detail, setDetail] = useState<any>(null)
  const [tab, setTab] = useState<'tree' | 'diff' | 'labels' | 'quality' | 'exports'>('tree')
  const [exportsList, setExportsList] = useState<any[]>([])
  const [exporting, setExporting] = useState(false)
  const [exportRange, setExportRange] = useState({ start: '', end: '' })
  const [newLabel, setNewLabel] = useState({ category: 'tu_khoa', value: '', node_id: '' })

  const activeDocId = Number(searchParams.get('docId') || 0)

  const loadDocs = async () => {
    const list = await apiFetch<any[]>('/api/documents')
    setDocs(list)
    if (activeDocId) {
      loadDetail(activeDocId)
    } else if (list.length > 0 && !detail) {
      loadDetail(list[0].id)
    }
  }

  const loadDetail = async (id: number) => {
    const d = await apiFetch(`/api/documents/${id}`)
    setDetail(d)
    setSearchParams({ docId: String(id) })
  }

  const loadExports = async () => {
    const list = await apiFetch<any[]>('/api/exports')
    setExportsList(list)
  }

  useEffect(() => {
    loadDocs()
    loadExports()
  }, [])

  const toggleDocSelect = (id: number) => {
    setSelectedDocIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))
  }

  const handleExport = async (formats: string[], merged = true) => {
    const ids = selectedDocIds.length > 0 ? selectedDocIds : detail ? [detail.id] : []
    if (ids.length === 0) {
      alert('Chưa chọn văn bản nào để xuất.')
      return
    }
    setExporting(true)
    try {
      const created = await apiFetch<any[]>('/api/exports', {
        method: 'POST',
        body: JSON.stringify({
          document_ids: ids,
          formats,
          merged,
          article_start: exportRange.start ? Number(exportRange.start) : null,
          article_end: exportRange.end ? Number(exportRange.end) : null,
        }),
      })
      await loadExports()
      setTab('exports')
      if (created.length === 1) {
        await downloadExportFile(created[0].id, created[0].filename)
      }
    } catch (e: any) {
      alert(e.message)
    } finally {
      setExporting(false)
    }
  }

  const addManualLabel = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!detail || !newLabel.value.trim()) return
    await apiFetch('/api/documents/labels', {
      method: 'POST',
      body: JSON.stringify({
        document_id: detail.id,
        node_id: newLabel.node_id ? Number(newLabel.node_id) : null,
        category: newLabel.category,
        value: newLabel.value.trim(),
        source: 'manual',
        confidence: 1.0,
      }),
    })
    setNewLabel({ category: 'tu_khoa', value: '', node_id: '' })
    loadDetail(detail.id)
  }

  const deleteLabel = async (labelId: number) => {
    await apiFetch(`/api/documents/labels/${labelId}`, { method: 'DELETE' })
    if (detail) loadDetail(detail.id)
  }

  const deleteDoc = async (docId: number) => {
    if (!confirm('Xóa văn bản này khỏi kho dữ liệu?')) return
    await apiFetch(`/api/documents/${docId}`, { method: 'DELETE' })
    setDetail(null)
    loadDocs()
  }

  const dieuNodes = (detail?.nodes || []).filter((n: any) => n.level === 'dieu')

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Dữ liệu & Kết quả ({docs.length} văn bản)</h1>
          <p className="text-sm text-slate-500">
            Duyệt cây Chương/Điều/Khoản, so sánh văn bản gốc vs sạch, chỉnh sửa nhãn và tải về 5 định dạng.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {['json', 'csv', 'xlsx', 'docx', 'pdf', 'jsonl'].map((fmt) => (
            <button
              key={fmt}
              disabled={exporting || docs.length === 0}
              onClick={() => handleExport([fmt], true)}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-white border border-slate-300 text-xs font-semibold uppercase text-slate-700 hover:bg-blue-50 hover:border-blue-400 hover:text-blue-700 disabled:opacity-50"
            >
              <Download className="w-3.5 h-3.5" /> {fmt}
            </button>
          ))}
        </div>
      </div>

      <div className="grid lg:grid-cols-12 gap-6">
        {/* Document List */}
        <div className="lg:col-span-4 bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden flex flex-col">
          <div className="p-3.5 border-b bg-slate-50 flex items-center justify-between">
            <span className="font-semibold text-sm text-slate-700">Thư viện văn bản</span>
            {selectedDocIds.length > 0 && (
              <span className="text-xs text-blue-600 font-medium">Đang chọn {selectedDocIds.length} để gộp</span>
            )}
          </div>
          <div className="divide-y divide-slate-100 max-h-[680px] overflow-y-auto">
            {docs.length === 0 ? (
              <div className="p-8 text-center text-sm text-slate-400">
                Chưa có văn bản nào. Hãy vào Dashboard để nạp dữ liệu mẫu hoặc tạo Job crawl.
              </div>
            ) : (
              docs.map((d) => (
                <div
                  key={d.id}
                  onClick={() => loadDetail(d.id)}
                  className={`p-3.5 cursor-pointer hover:bg-slate-50 transition flex items-start gap-2.5 ${
                    detail?.id === d.id ? 'bg-blue-50/70 border-l-4 border-blue-600' : ''
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={selectedDocIds.includes(d.id)}
                    onClick={(e) => e.stopPropagation()}
                    onChange={() => toggleDocSelect(d.id)}
                    className="mt-1"
                  />
                  <div className="flex-1 min-w-0">
                    <div className="font-medium text-sm text-slate-900 truncate">{d.ten}</div>
                    <div className="text-xs text-slate-500 mt-0.5 flex flex-wrap gap-x-2">
                      <span>{d.so_hieu || '—'}</span>
                      <span>• {d.total_articles} Điều</span>
                      <span>• CL: {d.quality_score}</span>
                    </div>
                    <div className="mt-1 flex items-center gap-1.5">
                      <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-600 text-[11px]">{d.linh_vuc}</span>
                      <span className="px-2 py-0.5 rounded bg-blue-50 text-blue-700 text-[11px]">{d.scope_info}</span>
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Document Detail */}
        <div className="lg:col-span-8 bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden flex flex-col">
          {!detail ? (
            <div className="p-12 text-center text-slate-400">Chọn một văn bản để xem chi tiết.</div>
          ) : (
            <>
              <div className="p-5 border-b border-slate-200">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h2 className="text-lg font-bold text-slate-900">{detail.ten}</h2>
                    <div className="text-xs text-slate-500 mt-1 flex flex-wrap gap-x-3 gap-y-1">
                      <span>Số hiệu: <strong>{detail.so_hieu || 'N/A'}</strong></span>
                      <span>Loại: {detail.loai_van_ban}</span>
                      <span>Lĩnh vực: {detail.linh_vuc}</span>
                      <span>Hiệu lực: {detail.tinh_trang_hieu_luc}</span>
                      <a href={detail.url} target="_blank" rel="noreferrer" className="text-blue-600 hover:underline inline-flex items-center gap-1">
                        Nguồn gốc <ExternalLink className="w-3 h-3" />
                      </a>
                    </div>
                  </div>
                  <button
                    onClick={() => deleteDoc(detail.id)}
                    className="p-1.5 text-slate-400 hover:text-red-600 rounded"
                    title="Xóa văn bản"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>

                {/* Tabs */}
                <div className="mt-4 flex flex-wrap gap-1 border-b border-slate-100 -mb-5">
                  {[
                    { id: 'tree', label: `Cây cấu trúc (${detail.nodes?.length || 0})` },
                    { id: 'diff', label: 'Gốc vs Đã làm sạch' },
                    { id: 'labels', label: `Nhãn (${detail.labels?.length || 0})` },
                    { id: 'quality', label: `Chất lượng (${detail.quality_score}/100)` },
                    { id: 'exports', label: `Lịch sử Export (${exportsList.length})` },
                  ].map((t) => (
                    <button
                      key={t.id}
                      onClick={() => setTab(t.id as any)}
                      className={`px-3.5 py-2 text-xs font-semibold border-b-2 transition ${
                        tab === t.id
                          ? 'border-blue-600 text-blue-700'
                          : 'border-transparent text-slate-500 hover:text-slate-800'
                      }`}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="p-5 overflow-y-auto max-h-[580px]">
                {/* Tab 1: Tree */}
                {tab === 'tree' && (
                  <div className="space-y-3">
                    {(detail.nodes || []).length === 0 ? (
                      <div className="text-sm text-slate-400">Văn bản chỉ lưu metadata hoặc chưa có node cấu trúc.</div>
                    ) : (
                      detail.nodes
                        .filter((n: any) => ['phan', 'chuong', 'muc', 'dieu'].includes(n.level))
                        .map((n: any) => (
                          <div
                            key={n.id}
                            className={`rounded-lg p-3 ${
                              n.level === 'dieu'
                                ? 'bg-slate-50 border border-slate-200 ml-3'
                                : 'bg-blue-50/60 border border-blue-100 font-semibold text-blue-900'
                            }`}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <div className="text-sm font-semibold text-slate-900">
                                {n.level === 'phan' && `PHẦN ${n.so_thu_tu}. ${n.tieu_de || ''}`}
                                {n.level === 'chuong' && `CHƯƠNG ${n.so_thu_tu}. ${n.tieu_de || ''}`}
                                {n.level === 'muc' && `MỤC ${n.so_thu_tu}. ${n.tieu_de || ''}`}
                                {n.level === 'dieu' && `Điều ${n.so_thu_tu}. ${n.tieu_de || ''}`}
                              </div>
                              {n.labels && n.labels.length > 0 && (
                                <div className="flex flex-wrap gap-1">
                                  {n.labels.slice(0, 3).map((lb: any) => (
                                    <span key={lb.id} className="px-2 py-0.5 rounded-full bg-purple-100 text-purple-700 text-[10px]">
                                      {lb.value}
                                    </span>
                                  ))}
                                </div>
                              )}
                            </div>
                            {n.noi_dung && (
                              <div className="mt-1.5 text-xs text-slate-700 whitespace-pre-wrap leading-relaxed">
                                {n.noi_dung}
                              </div>
                            )}
                          </div>
                        ))
                    )}
                  </div>
                )}

                {/* Tab 2: Raw vs Clean */}
                {tab === 'diff' && (
                  <div className="grid md:grid-cols-2 gap-4">
                    <div>
                      <div className="text-xs font-semibold text-slate-600 mb-1.5">Nội dung thô (Raw)</div>
                      <pre className="bg-slate-50 border rounded-lg p-3 text-xs whitespace-pre-wrap max-h-[480px] overflow-auto">
                        {(detail.raw_text || '').slice(0, 20000)}
                      </pre>
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-emerald-700 mb-1.5">Nội dung đã làm sạch (Clean NFC)</div>
                      <pre className="bg-emerald-50/40 border border-emerald-200 rounded-lg p-3 text-xs whitespace-pre-wrap max-h-[480px] overflow-auto">
                        {(detail.clean_text || '').slice(0, 20000)}
                      </pre>
                    </div>
                  </div>
                )}

                {/* Tab 3: Labels */}
                {tab === 'labels' && (
                  <div className="space-y-4">
                    <form onSubmit={addManualLabel} className="bg-slate-50 border rounded-lg p-3 flex flex-wrap gap-2 items-center">
                      <select
                        value={newLabel.category}
                        onChange={(e) => setNewLabel({ ...newLabel, category: e.target.value })}
                        className="border rounded px-2.5 py-1.5 text-xs bg-white"
                      >
                        <option value="linh_vuc">Lĩnh vực</option>
                        <option value="loai_dieu_khoan">Loại điều khoản</option>
                        <option value="tu_khoa">Từ khóa</option>
                        <option value="thuc_the">Thực thể</option>
                      </select>
                      <select
                        value={newLabel.node_id}
                        onChange={(e) => setNewLabel({ ...newLabel, node_id: e.target.value })}
                        className="border rounded px-2.5 py-1.5 text-xs bg-white max-w-[180px]"
                      >
                        <option value="">Cấp toàn văn bản</option>
                        {dieuNodes.map((dn: any) => (
                          <option key={dn.id} value={dn.id}>Điều {dn.so_thu_tu}</option>
                        ))}
                      </select>
                      <input
                        value={newLabel.value}
                        onChange={(e) => setNewLabel({ ...newLabel, value: e.target.value })}
                        placeholder="Nhập giá trị nhãn thủ công..."
                        className="flex-1 min-w-[180px] border rounded px-3 py-1.5 text-xs"
                      />
                      <button type="submit" className="inline-flex items-center gap-1 px-3 py-1.5 rounded bg-blue-600 text-white text-xs font-medium hover:bg-blue-700">
                        <Plus className="w-3.5 h-3.5" /> Thêm nhãn
                      </button>
                    </form>

                    <div className="divide-y border rounded-lg">
                      {(detail.labels || []).map((lb: any) => (
                        <div key={lb.id} className="p-2.5 text-xs flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2 flex-wrap">
                            <Tag className="w-3.5 h-3.5 text-purple-600" />
                            <span className="font-semibold text-slate-700">{lb.category}:</span>
                            <span className="text-slate-900">{lb.value}</span>
                            <span className={`px-1.5 py-0.5 rounded text-[10px] ${
                              lb.source === 'manual' ? 'bg-blue-100 text-blue-700' :
                              lb.source === 'llm' ? 'bg-amber-100 text-amber-800' : 'bg-slate-100 text-slate-600'
                            }`}>
                              {lb.source} ({Math.round((lb.confidence || 1) * 100)}%)
                            </span>
                          </div>
                          <button onClick={() => deleteLabel(lb.id)} className="text-slate-400 hover:text-red-600">
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Tab 4: Quality Report */}
                {tab === 'quality' && (
                  <div className="space-y-4">
                    <div className="flex items-center gap-4 p-4 rounded-xl bg-slate-50 border">
                      <div className="text-3xl font-bold text-blue-700">{detail.quality_score}/100</div>
                      <div>
                        <div className="font-semibold text-slate-900">
                          Xếp loại: {detail.quality_report?.grade || 'N/A'}
                        </div>
                        <div className="text-xs text-slate-500">
                          Chương: {detail.quality_report?.stats?.chapters ?? 0} • Điều: {detail.quality_report?.stats?.articles ?? 0} • Khoản: {detail.quality_report?.stats?.clauses ?? 0} • Điểm: {detail.quality_report?.stats?.points ?? 0}
                        </div>
                      </div>
                    </div>

                    {(detail.quality_report?.warnings || []).length === 0 ? (
                      <div className="p-4 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm flex items-center gap-2">
                        <CheckCircle2 className="w-4 h-4" /> Không có cảnh báo chất lượng nào!
                      </div>
                    ) : (
                      <div className="space-y-2">
                        <div className="text-xs font-semibold text-amber-800">Cảnh báo phát hiện:</div>
                        {detail.quality_report.warnings.map((w: string, i: number) => (
                          <div key={i} className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-900 flex items-start gap-2">
                            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                            <span>{w}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* Tab 5: Export History */}
                {tab === 'exports' && (
                  <div className="space-y-4">
                    <div className="p-3 bg-slate-50 border rounded-lg flex flex-wrap items-center gap-2 text-xs">
                      <span className="font-medium text-slate-700">Lọc khoảng Điều khi xuất (tùy chọn):</span>
                      <input
                        type="number"
                        placeholder="Từ Điều"
                        value={exportRange.start}
                        onChange={(e) => setExportRange({ ...exportRange, start: e.target.value })}
                        className="w-24 border rounded px-2 py-1"
                      />
                      <input
                        type="number"
                        placeholder="Đến Điều"
                        value={exportRange.end}
                        onChange={(e) => setExportRange({ ...exportRange, end: e.target.value })}
                        className="w-24 border rounded px-2 py-1"
                      />
                      <button
                        disabled={exporting}
                        onClick={() => handleExport(['json', 'csv', 'xlsx', 'docx', 'pdf'], true)}
                        className="px-3 py-1.5 rounded bg-blue-600 text-white font-medium hover:bg-blue-700"
                      >
                        Xuất đủ 5 định dạng
                      </button>
                    </div>

                    <div className="divide-y border rounded-lg">
                      {exportsList.length === 0 ? (
                        <div className="p-6 text-center text-xs text-slate-400">Chưa có lịch sử export.</div>
                      ) : (
                        exportsList.map((ex) => (
                          <div key={ex.id} className="p-3 text-xs flex items-center justify-between gap-3">
                            <div className="flex items-center gap-2">
                              <FileText className="w-4 h-4 text-blue-600" />
                              <div>
                                <div className="font-medium text-slate-900">{ex.filename}</div>
                                <div className="text-slate-500">
                                  {ex.format.toUpperCase()} • {(ex.file_size / 1024).toFixed(1)} KB • {ex.scope_desc}
                                </div>
                              </div>
                            </div>
                            <button
                              type="button"
                              onClick={() => downloadExportFile(ex.id, ex.filename)}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-emerald-50 text-emerald-700 border border-emerald-200 hover:bg-emerald-100 font-medium"
                            >
                              <Download className="w-3.5 h-3.5" /> Tải xuống
                            </button>
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
