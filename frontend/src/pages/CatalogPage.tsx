import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { CheckSquare, ExternalLink, Globe, PlayCircle, Plus, Search, Square, Trash2, X } from 'lucide-react'
import { apiFetch } from '../api/client'
import Pagination from '../components/Pagination'

const PAGE_SIZE = 10

interface CatalogItem {
  id: number
  ten: string
  so_hieu?: string
  nam?: number
  loai_van_ban: string
  linh_vuc?: string
  tu_khoa?: string
  nguon: string
  url?: string
  trang_thai: string
  error_message?: string
  document_id?: number
}

const STATUS_BADGE: Record<string, string> = {
  da_crawl: 'bg-emerald-100 text-emerald-700',
  chua_crawl: 'bg-slate-100 text-slate-700',
  loi: 'bg-red-100 text-red-700',
  not_found: 'bg-amber-100 text-amber-800',
}

const STATUS_LABEL: Record<string, string> = {
  da_crawl: 'Đã crawl',
  chua_crawl: 'Chưa crawl',
  loi: 'Lỗi',
  not_found: 'Không tìm thấy',
}

export default function CatalogPage() {
  const [items, setItems] = useState<CatalogItem[]>([])
  const [loading, setLoading] = useState(true)
  const [q, setQ] = useState('')
  const [filterDocType, setFilterDocType] = useState('')
  const [filterDomain, setFilterDomain] = useState('')
  const [filterStatus, setFilterStatus] = useState('')
  const [page, setPage] = useState(1)
  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [showAdd, setShowAdd] = useState(false)
  const [newItem, setNewItem] = useState({
    ten: '',
    so_hieu: '',
    nam: '',
    loai_van_ban: 'Luật',
    linh_vuc: '',
    nguon: 'vbpl',
    url: '',
    tu_khoa: '',
  })
  const navigate = useNavigate()

  const load = async () => {
    setLoading(true)
    try {
      const data = await apiFetch<CatalogItem[]>('/api/catalog')
      setItems(data)
    } catch (e: any) {
      alert(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [])

  const docTypes = useMemo(
    () => Array.from(new Set(items.map((i) => i.loai_van_ban).filter(Boolean) as string[])).sort(),
    [items],
  )

  const domains = useMemo(
    () => Array.from(new Set(items.map((i) => i.linh_vuc).filter(Boolean) as string[])).sort(),
    [items],
  )

  const filtered = useMemo(() => {
    return items.filter((it) => {
      if (q.trim()) {
        const low = q.toLowerCase()
        const hit =
          it.ten.toLowerCase().includes(low) ||
          (it.so_hieu || '').toLowerCase().includes(low) ||
          (it.tu_khoa || '').toLowerCase().includes(low)
        if (!hit) return false
      }
      if (filterDocType && it.loai_van_ban !== filterDocType) return false
      if (filterDomain && it.linh_vuc !== filterDomain) return false
      if (filterStatus && it.trang_thai !== filterStatus) return false
      return true
    })
  }, [items, q, filterDocType, filterDomain, filterStatus])

  useEffect(() => {
    setPage(1)
  }, [q, filterDocType, filterDomain, filterStatus])

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE))
  const currentPage = Math.min(page, totalPages)
  const paginatedItems = useMemo(() => {
    const start = (currentPage - 1) * PAGE_SIZE
    return filtered.slice(start, start + PAGE_SIZE)
  }, [filtered, currentPage])

  const pageIds = useMemo(() => paginatedItems.map((i) => i.id), [paginatedItems])
  const allOnPageSelected = pageIds.length > 0 && pageIds.every((id) => selectedIds.includes(id))

  const toggleSelect = (id: number) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))
  }

  const toggleSelectPage = () => {
    if (allOnPageSelected) {
      setSelectedIds((prev) => prev.filter((id) => !pageIds.includes(id)))
    } else {
      setSelectedIds((prev) => Array.from(new Set([...prev, ...pageIds])))
    }
  }

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newItem.ten.trim()) return
    try {
      await apiFetch('/api/catalog', {
        method: 'POST',
        body: JSON.stringify({
          ...newItem,
          nam: newItem.nam ? Number(newItem.nam) : null,
          url: newItem.url.trim() || null,
        }),
      })
      setShowAdd(false)
      setNewItem({ ten: '', so_hieu: '', nam: '', loai_van_ban: 'Luật', linh_vuc: '', nguon: 'vbpl', url: '', tu_khoa: '' })
      load()
    } catch (err: any) {
      alert(err.message)
    }
  }

  const handleDelete = async (id: number) => {
    if (!confirm('Xóa văn bản này khỏi danh mục?')) return
    await apiFetch(`/api/catalog/${id}`, { method: 'DELETE' })
    setSelectedIds((prev) => prev.filter((x) => x !== id))
    load()
  }

  const filteredIds = useMemo(() => filtered.map((i) => i.id), [filtered])
  const allFilteredSelected =
    filteredIds.length > 0 && filteredIds.every((id) => selectedIds.includes(id))

  const toggleSelectAllFiltered = () => {
    if (allFilteredSelected) {
      setSelectedIds((prev) => prev.filter((id) => !filteredIds.includes(id)))
    } else {
      setSelectedIds((prev) => Array.from(new Set([...prev, ...filteredIds])))
    }
  }

  const clearSelection = () => setSelectedIds([])

  const [syncingDrafts, setSyncingDrafts] = useState(false)

  const handleSyncDrafts = async () => {
    setSyncingDrafts(true)
    try {
      const res = await apiFetch('/api/catalog/sync-drafts?limit=15&max_pages=2', { method: 'POST' })
      alert(
        `Đồng bộ Dự thảo hoàn tất!\n• Tạo mới: ${res.created}\n• Cập nhật: ${res.updated}\n• Đã thông qua thành luật chính thức: ${res.promoted_count}`,
      )
      load()
    } catch (err: any) {
      alert(`Lỗi đồng bộ dự thảo: ${err.message}`)
    } finally {
      setSyncingDrafts(false)
    }
  }

  const goCreateJob = () => {
    if (selectedIds.length === 0) {
      navigate('/admin/create-job')
      return
    }
    const selectedSet = new Set(selectedIds)
    const selectedItems = items.filter((it) => selectedSet.has(it.id))
    const chinhphuCount = selectedItems.filter(
      (it) => it.nguon === 'chinhphu' || (it.url || '').includes('chinhphu.vn'),
    ).length
    const defaultSource = chinhphuCount >= selectedItems.length / 2 ? 'chinhphu' : 'vbpl'
    const query = selectedIds.length <= 50 ? `?ids=${selectedIds.join(',')}` : ''
    navigate(`/admin/create-job${query}`, {
      state: { selectedIds, defaultSource },
    })
  }

  const triggerResolveSelected = async () => {
    const ids = selectedIds.length > 0 ? selectedIds : filtered.slice(0, 10).map((i) => i.id)
    const job = await apiFetch('/api/jobs', {
      method: 'POST',
      body: JSON.stringify({
        loai_job: 'resolve',
        source: 'vbpl',
        scope_mode: 'selected',
        catalog_ids: ids,
      }),
    })
    navigate(`/admin/jobs?jobId=${job.id}`)
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Danh mục Luật ({items.length})</h1>
          <p className="text-sm text-slate-500">
            Toàn bộ Hiến pháp, Bộ luật và Luật Việt Nam hiện hành (100% URL đã xác thực trên <code>vbpl.vn</code>). Chọn nhiều văn bản để tạo Job crawl.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={toggleSelectAllFiltered}
            disabled={filtered.length === 0}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-indigo-200 bg-indigo-50 text-indigo-700 text-sm font-medium hover:bg-indigo-100 disabled:opacity-40"
          >
            {allFilteredSelected ? <Square className="w-4 h-4" /> : <CheckSquare className="w-4 h-4" />}
            {allFilteredSelected ? `Bỏ chọn tất cả (${filtered.length})` : `Chọn tất cả (${filtered.length})`}
          </button>
          {selectedIds.length > 0 && !allFilteredSelected && (
            <button
              onClick={clearSelection}
              className="inline-flex items-center gap-1 px-3 py-2 rounded-lg border border-slate-300 bg-white text-slate-600 text-sm hover:bg-slate-50"
            >
              Bỏ chọn ({selectedIds.length})
            </button>
          )}
          <button
            onClick={() => setShowAdd(true)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-300 bg-white text-slate-700 text-sm font-medium hover:bg-slate-50"
          >
            <Plus className="w-4 h-4" /> Thêm văn bản mới
          </button>
          <button
            onClick={triggerResolveSelected}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-blue-200 bg-blue-50 text-blue-700 text-sm font-medium hover:bg-blue-100"
          >
            <Globe className="w-4 h-4" /> Resolve URL ({selectedIds.length || '10 đầu'})
          </button>
          <button
            onClick={handleSyncDrafts}
            disabled={syncingDrafts}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-purple-200 bg-purple-50 text-purple-700 text-sm font-medium hover:bg-purple-100 disabled:opacity-50"
          >
            <Globe className="w-4 h-4" />
            {syncingDrafts ? 'Đang đồng bộ Dự thảo...' : 'Cập nhật Dự thảo'}
          </button>
          <button
            onClick={goCreateJob}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 text-white text-sm font-medium hover:bg-blue-700"
          >
            <PlayCircle className="w-4 h-4" />
            Crawl {selectedIds.length > 0 ? `(${selectedIds.length} đã chọn)` : ''}
          </button>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 flex flex-wrap gap-3 items-center">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
          <input
            type="text"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Tìm theo tên luật, số hiệu, từ khóa..."
            className="w-full pl-9 pr-3 py-2 border border-slate-300 rounded-lg text-sm"
          />
        </div>
        <select
          value={filterDocType}
          onChange={(e) => setFilterDocType(e.target.value)}
          className="border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white"
        >
          <option value="">Tất cả loại văn bản</option>
          {docTypes.map((t) => (
            <option key={t} value={t}>{t}</option>
          ))}
        </select>
        <select
          value={filterDomain}
          onChange={(e) => setFilterDomain(e.target.value)}
          className="border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white"
        >
          <option value="">Tất cả lĩnh vực</option>
          {domains.map((d) => (
            <option key={d} value={d}>{d}</option>
          ))}
        </select>
        <select
          value={filterStatus}
          onChange={(e) => setFilterStatus(e.target.value)}
          className="border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white"
        >
          <option value="">Tất cả trạng thái</option>
          <option value="chua_crawl">Chưa crawl</option>
          <option value="da_crawl">Đã crawl</option>
          <option value="loi">Lỗi</option>
          <option value="not_found">Không tìm thấy</option>
        </select>
      </div>

      {/* Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 border-b border-slate-200 text-xs text-slate-500 uppercase">
              <tr>
                <th className="p-3 w-10">
                  <input
                    type="checkbox"
                    checked={allOnPageSelected}
                    onChange={toggleSelectPage}
                    title="Chọn tất cả mục trên trang hiện tại"
                  />
                </th>
                <th className="p-3 text-left">Tên văn bản</th>
                <th className="p-3 text-left">Số hiệu</th>
                <th className="p-3 text-left">Lĩnh vực</th>
                <th className="p-3 text-left">Năm</th>
                <th className="p-3 text-left">Trạng thái</th>
                <th className="p-3 text-right">Thao tác</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr><td colSpan={7} className="p-8 text-center text-slate-400">Đang tải danh mục...</td></tr>
              ) : filtered.length === 0 ? (
                <tr><td colSpan={7} className="p-8 text-center text-slate-400">Không có mục nào khớp bộ lọc.</td></tr>
              ) : (
                paginatedItems.map((item) => (
                  <tr key={item.id} className="hover:bg-slate-50">
                    <td className="p-3">
                      <input
                        type="checkbox"
                        checked={selectedIds.includes(item.id)}
                        onChange={() => toggleSelect(item.id)}
                      />
                    </td>
                    <td className="p-3">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-medium text-slate-900">{item.ten}</span>
                        {item.loai_van_ban && (
                          <span className="px-2 py-0.5 rounded text-[11px] font-medium bg-indigo-50 text-indigo-700 border border-indigo-100">
                            {item.loai_van_ban}
                          </span>
                        )}
                      </div>
                      {item.url && (
                        <a
                          href={item.url}
                          target="_blank"
                          rel="noreferrer"
                          className="text-xs text-blue-600 hover:underline inline-flex items-center gap-1 mt-0.5"
                        >
                          {item.url.slice(0, 60)}... <ExternalLink className="w-3 h-3" />
                        </a>
                      )}
                      {item.error_message && (
                        <div className="text-xs text-red-500 mt-0.5">{item.error_message}</div>
                      )}
                    </td>
                    <td className="p-3 text-slate-600 whitespace-nowrap">{item.so_hieu || '—'}</td>
                    <td className="p-3 text-slate-600">{item.linh_vuc || '—'}</td>
                    <td className="p-3 text-slate-600">{item.nam || '—'}</td>
                    <td className="p-3">
                      <span className={`px-2.5 py-0.5 rounded-full text-xs font-medium ${STATUS_BADGE[item.trang_thai] || 'bg-slate-100'}`}>
                        {STATUS_LABEL[item.trang_thai] || item.trang_thai}
                      </span>
                    </td>
                    <td className="p-3 text-right whitespace-nowrap space-x-2">
                      {item.document_id && (
                        <button
                          onClick={() => navigate(`/admin/data?docId=${item.document_id}`)}
                          className="text-xs text-blue-600 hover:underline font-medium"
                        >
                          Xem dữ liệu
                        </button>
                      )}
                      <button
                        onClick={() => handleDelete(item.id)}
                        className="text-slate-400 hover:text-red-600 p-1"
                        title="Xóa"
                      >
                        <Trash2 className="w-4 h-4 inline" />
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        {!loading && (
          <Pagination
            page={currentPage}
            pageSize={PAGE_SIZE}
            totalItems={filtered.length}
            onPageChange={setPage}
          />
        )}
      </div>

      {/* Add Modal */}
      {showAdd && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
          <form onSubmit={handleAdd} className="bg-white rounded-xl max-w-lg w-full p-6 shadow-xl space-y-3">
            <div className="flex items-center justify-between border-b pb-2">
              <h3 className="font-bold text-slate-900">Thêm văn bản mới vào Danh mục</h3>
              <button type="button" onClick={() => setShowAdd(false)}><X className="w-5 h-5 text-slate-400" /></button>
            </div>
            <div>
              <label className="text-xs font-medium text-slate-600">Tên văn bản *</label>
              <input required value={newItem.ten} onChange={(e) => setNewItem({ ...newItem, ten: e.target.value })} className="mt-1 w-full border rounded-lg px-3 py-2 text-sm" placeholder="VD: Luật Dữ liệu 2024" />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-xs font-medium text-slate-600">Số hiệu</label>
                <input value={newItem.so_hieu} onChange={(e) => setNewItem({ ...newItem, so_hieu: e.target.value })} className="mt-1 w-full border rounded-lg px-3 py-2 text-sm" placeholder="VD: 60/2024/QH15" />
              </div>
              <div>
                <label className="text-xs font-medium text-slate-600">Năm ban hành</label>
                <input type="number" value={newItem.nam} onChange={(e) => setNewItem({ ...newItem, nam: e.target.value })} className="mt-1 w-full border rounded-lg px-3 py-2 text-sm" placeholder="2024" />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-xs font-medium text-slate-600">Lĩnh vực</label>
                <input value={newItem.linh_vuc} onChange={(e) => setNewItem({ ...newItem, linh_vuc: e.target.value })} className="mt-1 w-full border rounded-lg px-3 py-2 text-sm" placeholder="An ninh mạng & Công nghệ" />
              </div>
              <div>
                <label className="text-xs font-medium text-slate-600">Nguồn ưu tiên</label>
                <select value={newItem.nguon} onChange={(e) => setNewItem({ ...newItem, nguon: e.target.value })} className="mt-1 w-full border rounded-lg px-3 py-2 text-sm bg-white">
                  <option value="vbpl">vbpl.vn</option>
                  <option value="chinhphu">vanban.chinhphu.vn</option>
                </select>
              </div>
            </div>
            <div>
              <label className="text-xs font-medium text-slate-600">URL trực tiếp (để trống nếu muốn hệ thống tự resolve bằng từ khóa)</label>
              <input value={newItem.url} onChange={(e) => setNewItem({ ...newItem, url: e.target.value })} className="mt-1 w-full border rounded-lg px-3 py-2 text-sm" placeholder="https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=..." />
            </div>
            <div className="pt-2 flex justify-end gap-2">
              <button type="button" onClick={() => setShowAdd(false)} className="px-4 py-2 text-sm border rounded-lg">Hủy</button>
              <button type="submit" className="px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700">Lưu vào danh mục</button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
