import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  CheckCircle2,
  GitBranch,
  Globe,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { apiFetch } from '../api/client'
import Pagination from '../components/Pagination'

const PAGE_SIZE = 10

interface GraphStats {
  total_relations: number
  by_type: Record<string, number>
  linked_both_in_db: number
  sublaws_in_catalog: number
  sublaws_crawled: number
}

interface RelationRow {
  id: number
  source_document_id: number | null
  source_so_hieu: string
  source_ten: string | null
  target_document_id: number | null
  target_so_hieu: string
  target_ten: string | null
  relation_type: string
  note: string | null
  source: string
  confidence: number
}

const RELATION_META: Record<string, { label: string; cls: string }> = {
  guides: { label: 'Hướng dẫn thi hành', cls: 'bg-blue-100 text-blue-700' },
  amends: { label: 'Sửa đổi, bổ sung', cls: 'bg-amber-100 text-amber-800' },
  replaces: { label: 'Thay thế', cls: 'bg-red-100 text-red-700' },
  references: { label: 'Tham chiếu', cls: 'bg-slate-100 text-slate-700' },
}

export default function LegalGraphPage() {
  const navigate = useNavigate()
  const [stats, setStats] = useState<GraphStats | null>(null)
  const [relations, setRelations] = useState<RelationRow[]>([])
  const [loading, setLoading] = useState(true)
  const [busyAction, setBusyAction] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ type: 'ok' | 'err'; text: string } | null>(null)

  // Bộ lọc bảng quan hệ
  const [q, setQ] = useState('')
  const [filterType, setFilterType] = useState('')
  const [page, setPage] = useState(1)

  // Form khám phá tự động từ nguồn chính thống (luôn quét cạn toàn bộ)
  const [discSource, setDiscSource] = useState('chinhphu')
  const [discType, setDiscType] = useState('Nghị định')
  const [discYearFrom, setDiscYearFrom] = useState('2020')
  const [discKeyword, setDiscKeyword] = useState('')
  const [discRefresh, setDiscRefresh] = useState(false)
  const [discDedupOlder, setDiscDedupOlder] = useState(true)

  // Form thêm quan hệ thủ công
  const [showAddForm, setShowAddForm] = useState(false)
  const [newSrcSh, setNewSrcSh] = useState('')
  const [newSrcTen, setNewSrcTen] = useState('')
  const [newTgtSh, setNewTgtSh] = useState('')
  const [newTgtTen, setNewTgtTen] = useState('')
  const [newRelType, setNewRelType] = useState('guides')
  const [newNote, setNewNote] = useState('')

  const loadAll = async () => {
    setLoading(true)
    try {
      const params = new URLSearchParams()
      if (q.trim()) params.set('q', q.trim())
      if (filterType) params.set('relation_type', filterType)
      params.set('limit', '200')

      const [st, rels] = await Promise.all([
        apiFetch<GraphStats>('/api/admin/legal-graph/stats'),
        apiFetch<RelationRow[]>(`/api/admin/legal-graph/relations?${params.toString()}`),
      ])
      setStats(st)
      setRelations(rels)
    } catch (err: any) {
      setNotice({ type: 'err', text: err.message || 'Không tải được dữ liệu Legal Graph.' })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadAll()
  }, [filterType])

  const handleDiscover = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusyAction('discover')
    setNotice(null)
    try {
      const res = await apiFetch('/api/admin/legal-graph/discover', {
        method: 'POST',
        body: JSON.stringify({
          source: discSource,
          doc_type: discType,
          year_from: discYearFrom ? Number(discYearFrom) : null,
          keyword: discKeyword.trim() || null,
          refresh: discRefresh,
          deduplicate_older: discDedupOlder,
          run_async: true,
        }),
      })
      if (res.job_id) {
        navigate(`/admin/jobs?jobId=${res.job_id}`)
        return
      }
      const upgradedText = res.upgraded_older ? `, nâng cấp ${res.upgraded_older} bản cũ sang bản mới hơn` : ''
      setNotice({
        type: 'ok',
        text: `Quét cạn ${res.source} (${res.doc_type}): thu được ${res.discovered_raw} văn bản → loại bỏ ${res.deduplicated_older} bản cũ hơn cùng chủ đề → thêm mới ${res.added_to_catalog} mục vào Catalog${upgradedText} (bỏ qua ${res.skipped_existing} đã có), đã tự gán nhãn lĩnh vực & năm!`,
      })
      await loadAll()
    } catch (err: any) {
      setNotice({ type: 'err', text: err.message || 'Lỗi quét danh mục từ nguồn.' })
    } finally {
      setBusyAction(null)
    }
  }

  const handleRebuild = async () => {
    setBusyAction('rebuild')
    setNotice(null)
    try {
      const res = await apiFetch('/api/admin/legal-graph/rebuild', { method: 'POST' })
      setNotice({
        type: 'ok',
        text: `Đã xây dựng lại Legal Graph trên ${res.total_documents_scanned} văn bản: +${res.auto_extracted_added} quan hệ trích xuất tự động, khớp thêm ${res.newly_linked} liên kết ID, tổng ${res.total_relations} quan hệ.`,
      })
      await loadAll()
    } catch (err: any) {
      setNotice({ type: 'err', text: err.message || 'Lỗi rebuild Legal Graph.' })
    } finally {
      setBusyAction(null)
    }
  }

  const handleImportSeed = async () => {
    setBusyAction('seed')
    setNotice(null)
    try {
      const res = await apiFetch('/api/admin/legal-graph/import-sublaws', { method: 'POST' })
      setNotice({
        type: 'ok',
        text: `Đã đồng bộ danh mục seed mồi (${res.total_sublaws} Nghị định/Thông tư): +${res.catalog_added} mục Catalog, +${res.relations_added} quan hệ mới.`,
      })
      await loadAll()
    } catch (err: any) {
      setNotice({ type: 'err', text: err.message || 'Lỗi nạp seed dưới luật.' })
    } finally {
      setBusyAction(null)
    }
  }

  const handleCreateRelation = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newSrcSh.trim() || !newTgtSh.trim()) return
    setBusyAction('create')
    setNotice(null)
    try {
      await apiFetch('/api/admin/legal-graph/relations', {
        method: 'POST',
        body: JSON.stringify({
          source_so_hieu: newSrcSh.trim(),
          source_ten: newSrcTen.trim() || null,
          target_so_hieu: newTgtSh.trim(),
          target_ten: newTgtTen.trim() || null,
          relation_type: newRelType,
          note: newNote.trim() || null,
        }),
      })
      setNewSrcSh('')
      setNewSrcTen('')
      setNewTgtSh('')
      setNewTgtTen('')
      setNewNote('')
      setShowAddForm(false)
      setNotice({ type: 'ok', text: 'Đã thêm quan hệ pháp lý vào Legal Graph.' })
      await loadAll()
    } catch (err: any) {
      setNotice({ type: 'err', text: err.message || 'Không thể thêm quan hệ.' })
    } finally {
      setBusyAction(null)
    }
  }

  const handleDeleteRelation = async (id: number) => {
    if (!confirm('Xóa quan hệ pháp lý này khỏi Legal Graph?')) return
    try {
      await apiFetch(`/api/admin/legal-graph/relations/${id}`, { method: 'DELETE' })
      setRelations((prev) => prev.filter((r) => r.id !== id))
      await loadAll()
    } catch (err: any) {
      setNotice({ type: 'err', text: err.message || 'Lỗi xóa quan hệ.' })
    }
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
            <GitBranch className="w-6 h-6 text-blue-600" />
            Đồ thị Pháp lý & Văn bản Dưới luật
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Tự động khám phá Nghị định / Thông tư từ nguồn nhà nước và quản lý liên kết sửa đổi, thay thế, hướng dẫn.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={handleImportSeed}
            disabled={busyAction !== null}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white text-slate-700 text-xs font-medium hover:bg-slate-50 disabled:opacity-50"
          >
            <Sparkles className="w-3.5 h-3.5 text-amber-500" />
            Nạp seed mồi
          </button>
          <button
            onClick={handleRebuild}
            disabled={busyAction !== null}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-blue-600 text-white text-xs font-medium hover:bg-blue-700 disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${busyAction === 'rebuild' ? 'animate-spin' : ''}`} />
            {busyAction === 'rebuild' ? 'Đang quét...' : 'Quét & Xây dựng lại Graph'}
          </button>
        </div>
      </div>

      {notice && (
        <div
          className={`rounded-xl px-4 py-3 text-sm border ${
            notice.type === 'ok'
              ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
              : 'bg-red-50 border-red-200 text-red-700'
          }`}
        >
          {notice.text}
        </div>
      )}

      {/* Visual Analytics Dashboard — trực quan hóa Đồ thị Pháp lý */}
      {(() => {
        const totalRel = stats?.total_relations || 0
        const guides = stats?.by_type?.guides || 0
        const amends = stats?.by_type?.amends || 0
        const replaces = stats?.by_type?.replaces || 0
        const refs = stats?.by_type?.references || 0
        const linked = stats?.linked_both_in_db || 0
        const linkedPct = totalRel > 0 ? Math.round((linked * 100) / totalRel) : 0
        const catTotal = stats?.sublaws_in_catalog || 0
        const crawledTotal = stats?.sublaws_crawled || 0
        const crawlPct = catTotal > 0 ? Math.min(100, Math.round((crawledTotal * 100) / catTotal)) : 0

        const segments = [
          { key: 'amends', label: 'Sửa đổi, bổ sung', count: amends, color: 'bg-amber-500', dot: 'bg-amber-500' },
          { key: 'replaces', label: 'Thay thế', count: replaces, color: 'bg-rose-500', dot: 'bg-rose-500' },
          { key: 'guides', label: 'Hướng dẫn thi hành', count: guides, color: 'bg-blue-500', dot: 'bg-blue-500' },
          { key: 'references', label: 'Tham chiếu', count: refs, color: 'bg-slate-400', dot: 'bg-slate-400' },
        ]

        return (
          <div className="grid lg:grid-cols-3 gap-4">
            {/* Biểu đồ phân bố loại liên kết */}
            <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-5 space-y-4">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">Phân bố các mối liên kết giữa văn bản</h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Mỗi liên kết nối 1 văn bản nguồn (vd: Nghị định) tới 1 văn bản đích (vd: Luật gốc hoặc Nghị định cũ bị thay thế).
                  </p>
                </div>
                <div className="text-right shrink-0">
                  <div className="text-2xl font-bold text-slate-900">{totalRel.toLocaleString()}</div>
                  <div className="text-[11px] text-slate-400">tổng mối liên kết</div>
                </div>
              </div>

              {/* Stacked Bar */}
              <div className="w-full h-4 rounded-full bg-slate-100 overflow-hidden flex">
                {totalRel > 0 &&
                  segments.map((seg) => {
                    const pct = (seg.count * 100) / totalRel
                    if (pct <= 0) return null
                    return (
                      <div
                        key={seg.key}
                        style={{ width: `${pct}%` }}
                        className={`${seg.color} h-full transition-all`}
                        title={`${seg.label}: ${seg.count} (${pct.toFixed(1)}%)`}
                      />
                    )
                  })}
              </div>

              {/* Legend Grid */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                {segments.map((seg) => {
                  const pct = totalRel > 0 ? Math.round((seg.count * 100) / totalRel) : 0
                  return (
                    <div key={seg.key} className="rounded-lg border border-slate-100 bg-slate-50/70 p-2.5">
                      <div className="flex items-center gap-1.5 text-xs text-slate-600">
                        <span className={`w-2.5 h-2.5 rounded-full ${seg.dot}`} />
                        <span className="truncate">{seg.label}</span>
                      </div>
                      <div className="mt-1 flex items-baseline gap-1.5">
                        <span className="text-lg font-bold text-slate-900">{seg.count.toLocaleString()}</span>
                        <span className="text-[11px] text-slate-400">({pct}%)</span>
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>

            {/* 2 Thanh tiến độ trực quan */}
            <div className="bg-white rounded-xl border border-slate-200 p-5 flex flex-col justify-between gap-4">
              <div>
                <div className="flex items-center justify-between text-xs mb-1.5">
                  <span className="font-semibold text-slate-700">Liên kết đã có đủ 2 văn bản trong DB</span>
                  <span className="font-bold text-emerald-700">{linkedPct}%</span>
                </div>
                <div className="w-full h-2.5 rounded-full bg-slate-100 overflow-hidden">
                  <div className="h-full bg-emerald-500 rounded-full transition-all" style={{ width: `${linkedPct}%` }} />
                </div>
                <div className="text-[11px] text-slate-500 mt-1">
                  <strong>{linked.toLocaleString()}</strong> / {totalRel.toLocaleString()} liên kết đã có cả văn bản nguồn &amp; đích trong kho để mở xem chéo.
                </div>
              </div>

              <div className="border-t border-slate-100 pt-3">
                <div className="flex items-center justify-between text-xs mb-1.5">
                  <span className="font-semibold text-slate-700">Độ phủ crawl Nghị định / Thông tư</span>
                  <span className="font-bold text-indigo-700">{crawlPct}%</span>
                </div>
                <div className="w-full h-2.5 rounded-full bg-slate-100 overflow-hidden">
                  <div className="h-full bg-indigo-500 rounded-full transition-all" style={{ width: `${crawlPct}%` }} />
                </div>
                <div className="flex items-center justify-between text-[11px] text-slate-500 mt-1">
                  <span>
                    Đã crawl <strong>{crawledTotal}</strong> / {catTotal} mục Catalog
                  </span>
                  <Link to="/admin/catalog" className="text-blue-600 hover:underline font-medium">
                    Mở Danh mục →
                  </Link>
                </div>
              </div>
            </div>
          </div>
        )
      })()}

      {/* Auto-Discovery Panel */}
      <div className="bg-white rounded-xl border border-slate-200 p-5">
        <div className="flex items-center gap-2 mb-3">
          <Globe className="w-4 h-4 text-blue-600" />
          <h2 className="font-semibold text-slate-900 text-sm">
            Tự động khám phá Nghị định / Thông tư từ nguồn chính thống (Auto-Discovery)
          </h2>
        </div>
        <p className="text-xs text-slate-500 mb-4">
          Quét cạn toàn bộ danh mục từ sitemap <code>vbpl.vn</code> hoặc <code>vanban.chinhphu.vn</code> cho đến hết,
          sau đó tự động loại bỏ các bản cũ hơn cùng chủ đề (ưu tiên bản mới nhất) và gán nhãn lĩnh vực, năm ban hành.
        </p>

        <form onSubmit={handleDiscover} className="grid sm:grid-cols-2 lg:grid-cols-5 gap-3 items-end">
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">Nguồn chính thống</label>
            <select
              value={discSource}
              onChange={(e) => setDiscSource(e.target.value)}
              className="w-full border border-slate-300 rounded-lg px-2.5 py-2 text-xs bg-white"
            >
              <option value="chinhphu">Công báo Chính phủ (100% tiếng Việt có dấu — mọi loại VB)</option>
              <option value="vbpl">vbpl.vn (Tự fallback sang Công báo nếu bị 403)</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">Loại văn bản</label>
            <select
              value={discType}
              onChange={(e) => setDiscType(e.target.value)}
              className="w-full border border-slate-300 rounded-lg px-2.5 py-2 text-xs bg-white"
            >
              <option value="Nghị định">Nghị định</option>
              <option value="Thông tư">Thông tư</option>
              <option value="Nghị quyết">Nghị quyết</option>
              <option value="Luật">Luật / Bộ luật</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">Từ năm</label>
            <input
              type="number"
              value={discYearFrom}
              onChange={(e) => setDiscYearFrom(e.target.value)}
              placeholder="2020"
              className="w-full border border-slate-300 rounded-lg px-2.5 py-2 text-xs"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">Từ khóa (tùy chọn)</label>
            <input
              type="text"
              value={discKeyword}
              onChange={(e) => setDiscKeyword(e.target.value)}
              placeholder="vd: giao thông, đất đai..."
              className="w-full border border-slate-300 rounded-lg px-2.5 py-2 text-xs"
            />
          </div>
          <div>
            <button
              type="submit"
              disabled={busyAction !== null}
              className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold disabled:opacity-50 transition"
            >
              <Globe className="w-3.5 h-3.5" />
              {busyAction === 'discover' ? 'Đang quét cạn...' : 'Quét cạn từ nguồn'}
            </button>
          </div>
        </form>
        <div className="flex flex-wrap items-center gap-5 mt-3">
          <label className="inline-flex items-center gap-2 text-xs text-slate-600 cursor-pointer">
            <input
              type="checkbox"
              checked={discDedupOlder}
              onChange={(e) => setDiscDedupOlder(e.target.checked)}
              className="rounded border-slate-300"
            />
            Loại bỏ văn bản cũ hơn cùng chủ đề (ưu tiên bản mới nhất) &amp; tự gán nhãn lĩnh vực, năm
          </label>
          <label className="inline-flex items-center gap-2 text-xs text-slate-500 cursor-pointer">
            <input
              type="checkbox"
              checked={discRefresh}
              onChange={(e) => setDiscRefresh(e.target.checked)}
              className="rounded border-slate-300"
            />
            Tải mới lại sitemap trực tiếp từ máy chủ (bỏ qua cache cục bộ)
          </label>
        </div>
      </div>

      {/* Relations Management Table */}
      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <div className="p-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
              <input
                type="text"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && loadAll()}
                placeholder="Tìm theo số hiệu hoặc tên văn bản..."
                className="pl-8 pr-3 py-1.5 text-xs border border-slate-300 rounded-lg w-64"
              />
            </div>
            <select
              value={filterType}
              onChange={(e) => setFilterType(e.target.value)}
              className="border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs bg-white"
            >
              <option value="">Tất cả loại quan hệ</option>
              <option value="guides">Hướng dẫn thi hành (guides)</option>
              <option value="amends">Sửa đổi, bổ sung (amends)</option>
              <option value="replaces">Thay thế (replaces)</option>
              <option value="references">Tham chiếu (references)</option>
            </select>
            <button
              onClick={loadAll}
              className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs hover:bg-slate-50"
            >
              Lọc
            </button>
          </div>

          <button
            onClick={() => setShowAddForm((v) => !v)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-medium hover:bg-slate-800"
          >
            <Plus className="w-3.5 h-3.5" />
            Thêm quan hệ thủ công
          </button>
        </div>

        {showAddForm && (
          <form onSubmit={handleCreateRelation} className="p-4 bg-slate-50 border-b border-slate-200 grid sm:grid-cols-3 gap-3">
            <input
              type="text"
              required
              value={newSrcSh}
              onChange={(e) => setNewSrcSh(e.target.value)}
              placeholder="Số hiệu nguồn (vd: 168/2024/NĐ-CP)"
              className="border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs bg-white"
            />
            <select
              value={newRelType}
              onChange={(e) => setNewRelType(e.target.value)}
              className="border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs bg-white"
            >
              <option value="guides">Hướng dẫn thi hành (guides)</option>
              <option value="amends">Sửa đổi, bổ sung (amends)</option>
              <option value="replaces">Thay thế (replaces)</option>
              <option value="references">Tham chiếu (references)</option>
            </select>
            <input
              type="text"
              required
              value={newTgtSh}
              onChange={(e) => setNewTgtSh(e.target.value)}
              placeholder="Số hiệu đích (vd: 36/2024/QH15)"
              className="border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs bg-white"
            />
            <input
              type="text"
              value={newSrcTen}
              onChange={(e) => setNewSrcTen(e.target.value)}
              placeholder="Tên văn bản nguồn (tùy chọn)"
              className="border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs bg-white"
            />
            <input
              type="text"
              value={newTgtTen}
              onChange={(e) => setNewTgtTen(e.target.value)}
              placeholder="Tên văn bản đích (tùy chọn)"
              className="border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs bg-white"
            />
            <div className="flex gap-2">
              <input
                type="text"
                value={newNote}
                onChange={(e) => setNewNote(e.target.value)}
                placeholder="Ghi chú ngắn..."
                className="flex-1 border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs bg-white"
              />
              <button
                type="submit"
                disabled={busyAction !== null}
                className="px-3 py-1.5 rounded-lg bg-blue-600 text-white text-xs font-medium hover:bg-blue-700"
              >
                Lưu
              </button>
            </div>
          </form>
        )}

        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 text-slate-600 uppercase text-[11px] border-b border-slate-200">
              <tr>
                <th className="px-4 py-2.5">Văn bản nguồn</th>
                <th className="px-4 py-2.5">Quan hệ</th>
                <th className="px-4 py-2.5">Văn bản đích</th>
                <th className="px-4 py-2.5">Nguồn tạo</th>
                <th className="px-4 py-2.5 text-right">Thao tác</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr>
                  <td colSpan={5} className="px-4 py-8 text-center text-slate-400">
                    Đang tải đồ thị pháp lý...
                  </td>
                </tr>
              ) : relations.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-4 py-8 text-center text-slate-400">
                    Chưa có quan hệ nào phù hợp bộ lọc.
                  </td>
                </tr>
              ) : (
                relations
                  .slice((Math.min(page, Math.max(1, Math.ceil(relations.length / PAGE_SIZE))) - 1) * PAGE_SIZE, Math.min(page, Math.max(1, Math.ceil(relations.length / PAGE_SIZE))) * PAGE_SIZE)
                  .map((r) => {
                  const meta = RELATION_META[r.relation_type] || RELATION_META.references
                  return (
                    <tr key={r.id} className="hover:bg-slate-50/70">
                      <td className="px-4 py-2.5 max-w-xs">
                        <div className="flex items-center gap-1.5">
                          <span className="font-mono font-semibold text-slate-800">{r.source_so_hieu}</span>
                          {r.source_document_id ? (
                            <span className="inline-flex items-center gap-0.5 text-[10px] text-emerald-700 bg-emerald-50 px-1.5 py-0.5 rounded">
                              <CheckCircle2 className="w-2.5 h-2.5" /> Đã crawl
                            </span>
                          ) : (
                            <span className="text-[10px] text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">
                              Chưa crawl
                            </span>
                          )}
                        </div>
                        {r.source_ten && (
                          <div className="text-[11px] text-slate-500 line-clamp-1 mt-0.5">{r.source_ten}</div>
                        )}
                      </td>
                      <td className="px-4 py-2.5 whitespace-nowrap">
                        <span className={`px-2 py-0.5 rounded text-[11px] font-medium ${meta.cls}`}>
                          {meta.label}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 max-w-xs">
                        <div className="flex items-center gap-1.5">
                          <span className="font-mono font-semibold text-slate-800">{r.target_so_hieu}</span>
                          {r.target_document_id ? (
                            <span className="inline-flex items-center gap-0.5 text-[10px] text-emerald-700 bg-emerald-50 px-1.5 py-0.5 rounded">
                              <CheckCircle2 className="w-2.5 h-2.5" /> Đã crawl
                            </span>
                          ) : (
                            <span className="text-[10px] text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">
                              Chưa crawl
                            </span>
                          )}
                        </div>
                        {r.target_ten && (
                          <div className="text-[11px] text-slate-500 line-clamp-1 mt-0.5">{r.target_ten}</div>
                        )}
                      </td>
                      <td className="px-4 py-2.5 whitespace-nowrap">
                        <span className="text-[11px] text-slate-600">{r.source}</span>
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        <button
                          onClick={() => handleDeleteRelation(r.id)}
                          title="Xóa quan hệ"
                          className="p-1.5 rounded-lg text-slate-400 hover:text-red-600 hover:bg-red-50 transition"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
        {!loading && (
          <Pagination
            page={Math.min(page, Math.max(1, Math.ceil(relations.length / PAGE_SIZE)))}
            pageSize={PAGE_SIZE}
            totalItems={relations.length}
            onPageChange={setPage}
          />
        )}
      </div>
    </div>
  )
}
