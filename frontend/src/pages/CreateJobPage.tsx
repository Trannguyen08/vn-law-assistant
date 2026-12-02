import { useEffect, useState } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { Clock, PlayCircle } from 'lucide-react'
import { apiFetch } from '../api/client'

export default function CreateJobPage() {
  const [searchParams] = useSearchParams()
  const location = useLocation()
  const navigate = useNavigate()

  const navState = (location.state || {}) as { selectedIds?: number[]; defaultSource?: string }
  const queryIds = (searchParams.get('ids') || '')
    .split(',')
    .map((s) => Number(s.trim()))
    .filter((n) => n > 0)
  const preselectedIds =
    Array.isArray(navState.selectedIds) && navState.selectedIds.length > 0
      ? navState.selectedIds
      : queryIds

  const [catalog, setCatalog] = useState<any[]>([])
  const [catalogQuery, setCatalogQuery] = useState('')
  const [sources, setSources] = useState<any[]>([])
  const [submitting, setSubmitting] = useState(false)

  const [form, setForm] = useState({
    ten_job: '',
    loai_job: 'crawl',
    source: navState.defaultSource || 'vbpl',
    scope_mode: preselectedIds.length > 0 ? 'selected' : 'selected',
    catalog_ids: preselectedIds,
    filter_linh_vuc: '',
    filter_nam: '',
    filter_loai_van_ban: '',
    detail_mode: 'full',
    first_n: 50,
    article_start: 10,
    article_end: 30,
    selected_chapters_str: 'I, II',
    do_clean: true,
    do_label_rule: true,
    do_label_llm: false,
    do_index: true,
    export_formats: [] as string[],
    overwrite: false,
    rate_limit_rps: 1.0,
    cron_expression: '',
  })

  useEffect(() => {
    apiFetch('/api/catalog').then(setCatalog).catch(() => {})
    apiFetch('/api/catalog/sources').then(setSources).catch(() => {})
  }, [])

  const domains = Array.from(new Set(catalog.map((c) => c.linh_vuc).filter(Boolean))).sort()

  const toggleFormat = (fmt: string) => {
    setForm((prev) => ({
      ...prev,
      export_formats: prev.export_formats.includes(fmt)
        ? prev.export_formats.filter((x) => x !== fmt)
        : [...prev.export_formats, fmt],
    }))
  }

  const toggleCatalogId = (id: number) => {
    setForm((prev) => ({
      ...prev,
      catalog_ids: prev.catalog_ids.includes(id)
        ? prev.catalog_ids.filter((x) => x !== id)
        : [...prev.catalog_ids, id],
    }))
  }

  const submitJob = async (withSchedule: boolean) => {
    if (form.scope_mode === 'selected' && form.loai_job === 'crawl' && form.catalog_ids.length === 0) {
      alert('Vui lòng chọn ít nhất 1 văn bản trong danh sách bên dưới (hoặc chuyển phạm vi sang Toàn bộ / Bộ lọc).')
      return
    }
    if (withSchedule && !form.cron_expression.trim()) {
      alert('Vui lòng nhập biểu thức cron 5 trường (ví dụ: 0 2 * * *).')
      return
    }

    setSubmitting(true)
    try {
      const payload = {
        ten_job: form.ten_job.trim() || null,
        loai_job: form.loai_job,
        source: form.source,
        scope_mode: form.scope_mode,
        catalog_ids: form.catalog_ids,
        filter_linh_vuc: form.filter_linh_vuc || null,
        filter_nam: form.filter_nam ? Number(form.filter_nam) : null,
        filter_loai_van_ban: form.filter_loai_van_ban || null,
        detail_mode: form.detail_mode,
        first_n: form.detail_mode === 'first_n' ? Number(form.first_n) : null,
        article_start: form.detail_mode === 'range' ? Number(form.article_start) : null,
        article_end: form.detail_mode === 'range' ? Number(form.article_end) : null,
        selected_chapters:
          form.detail_mode === 'chapters'
            ? form.selected_chapters_str.split(',').map((s) => s.trim()).filter(Boolean)
            : [],
        do_clean: form.do_clean,
        do_label_rule: form.do_label_rule,
        do_label_llm: form.do_label_llm,
        do_index: form.do_index,
        export_formats: form.export_formats,
        overwrite: form.overwrite,
        rate_limit_rps: Number(form.rate_limit_rps) || 1.0,
        cron_expression: withSchedule ? form.cron_expression.trim() : null,
      }

      const job = await apiFetch('/api/jobs', {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      navigate(`/admin/jobs?jobId=${job.id}`)
    } catch (e: any) {
      alert(e.message)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="space-y-6 max-w-4xl">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Tạo Job Thu thập & Xử lý Dữ liệu</h1>
        <p className="text-sm text-slate-500">
          Cấu hình nguồn crawl, phạm vi văn bản, mức chi tiết Điều/Khoản, pipeline xử lý và định dạng xuất.
        </p>
      </div>

      <div className="bg-white rounded-xl border border-slate-200 p-6 shadow-sm space-y-6">
        {/* 1. Tên & Nguồn */}
        <div className="grid md:grid-cols-3 gap-4">
          <div className="md:col-span-2">
            <label className="text-xs font-semibold text-slate-600 uppercase">Tên Job (tùy chọn)</label>
            <input
              value={form.ten_job}
              onChange={(e) => setForm({ ...form, ten_job: e.target.value })}
              placeholder="Để trống để hệ thống tự đặt tên..."
              className="mt-1 w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="text-xs font-semibold text-slate-600 uppercase">Nguồn dữ liệu</label>
            <select
              value={form.source}
              onChange={(e) => setForm({ ...form, source: e.target.value })}
              className="mt-1 w-full border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white"
            >
              {(sources.length ? sources : [{ name: 'vbpl', display_name: 'vbpl.vn' }, { name: 'chinhphu', display_name: 'vanban.chinhphu.vn' }]).map((s) => (
                <option key={s.name} value={s.name}>{s.display_name}</option>
              ))}
            </select>
          </div>
        </div>

        {/* 2. Phạm vi */}
        <div className="border-t pt-4 space-y-3">
          <label className="text-xs font-semibold text-slate-600 uppercase block">Phạm vi thu thập</label>
          <div className="flex flex-wrap gap-4 text-sm">
            {[
              { id: 'selected', label: `Văn bản đã chọn (${form.catalog_ids.length})` },
              { id: 'all', label: `Toàn bộ danh mục (${catalog.length} văn bản)` },
              { id: 'filter', label: 'Lọc theo lĩnh vực / loại / năm' },
            ].map((opt) => (
              <label key={opt.id} className="inline-flex items-center gap-2 cursor-pointer">
                <input
                  type="radio"
                  name="scope_mode"
                  checked={form.scope_mode === opt.id}
                  onChange={() => setForm({ ...form, scope_mode: opt.id })}
                />
                <span>{opt.label}</span>
              </label>
            ))}
          </div>

          {form.scope_mode === 'selected' && (
            <div className="space-y-2">
              <input
                type="text"
                value={catalogQuery}
                onChange={(e) => setCatalogQuery(e.target.value)}
                placeholder="Tìm nhanh văn bản trong danh mục (vd: Luật Du lịch, Luật Đất đai, 2024)..."
                className="w-full border border-slate-300 rounded-lg px-3 py-1.5 text-xs"
              />
              <div className="border border-slate-200 rounded-lg max-h-56 overflow-y-auto p-2 bg-slate-50 grid sm:grid-cols-2 gap-1.5">
                {catalog
                  .filter((c) => {
                    if (!catalogQuery.trim()) return true
                    const q = catalogQuery.toLowerCase()
                    return (
                      c.ten.toLowerCase().includes(q) ||
                      (c.so_hieu || '').toLowerCase().includes(q) ||
                      (c.linh_vuc || '').toLowerCase().includes(q)
                    )
                  })
                  .map((c) => (
                    <label key={c.id} className="flex items-center gap-2 text-xs p-1.5 rounded hover:bg-white cursor-pointer">
                      <input
                        type="checkbox"
                        checked={form.catalog_ids.includes(c.id)}
                        onChange={() => toggleCatalogId(c.id)}
                      />
                      <span className="truncate" title={c.ten}>{c.ten}</span>
                    </label>
                  ))}
              </div>
            </div>
          )}

          {form.scope_mode === 'filter' && (
            <div className="grid sm:grid-cols-3 gap-3 bg-slate-50 p-3 rounded-lg border">
              <select
                value={form.filter_linh_vuc}
                onChange={(e) => setForm({ ...form, filter_linh_vuc: e.target.value })}
                className="border rounded-lg px-3 py-2 text-sm bg-white"
              >
                <option value="">Tất cả lĩnh vực</option>
                {domains.map((d: any) => <option key={d} value={d}>{d}</option>)}
              </select>
              <select
                value={form.filter_loai_van_ban}
                onChange={(e) => setForm({ ...form, filter_loai_van_ban: e.target.value })}
                className="border rounded-lg px-3 py-2 text-sm bg-white"
              >
                <option value="">Tất cả loại văn bản</option>
                <option value="Hiến pháp">Hiến pháp</option>
                <option value="Bộ luật">Bộ luật</option>
                <option value="Luật">Luật</option>
                <option value="Nghị định">Nghị định</option>
              </select>
              <input
                type="number"
                value={form.filter_nam}
                onChange={(e) => setForm({ ...form, filter_nam: e.target.value })}
                placeholder="Năm ban hành (vd: 2024)"
                className="border rounded-lg px-3 py-2 text-sm"
              />
            </div>
          )}
        </div>

        {/* 3. Mức chi tiết */}
        <div className="border-t pt-4 space-y-3">
          <label className="text-xs font-semibold text-slate-600 uppercase block">Mức chi tiết nội dung</label>
          <div className="grid sm:grid-cols-5 gap-2 text-sm">
            {[
              { id: 'full', label: 'Toàn bộ nội dung' },
              { id: 'first_n', label: 'N Điều đầu' },
              { id: 'range', label: 'Khoảng Điều' },
              { id: 'chapters', label: 'Theo Chương' },
              { id: 'metadata_only', label: 'Chỉ metadata' },
            ].map((m) => (
              <button
                type="button"
                key={m.id}
                onClick={() => setForm({ ...form, detail_mode: m.id })}
                className={`px-3 py-2 rounded-lg border text-xs font-medium transition ${
                  form.detail_mode === m.id
                    ? 'bg-blue-50 border-blue-500 text-blue-700'
                    : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'
                }`}
              >
                {m.label}
              </button>
            ))}
          </div>

          {form.detail_mode === 'first_n' && (
            <div className="flex items-center gap-2 text-sm">
              <span>Số Điều đầu tiên cần lấy:</span>
              <input
                type="number"
                min={1}
                value={form.first_n}
                onChange={(e) => setForm({ ...form, first_n: Number(e.target.value) })}
                className="w-24 border rounded-lg px-3 py-1.5"
              />
            </div>
          )}

          {form.detail_mode === 'range' && (
            <div className="flex items-center gap-3 text-sm">
              <span>Từ Điều:</span>
              <input
                type="number"
                min={1}
                value={form.article_start}
                onChange={(e) => setForm({ ...form, article_start: Number(e.target.value) })}
                className="w-24 border rounded-lg px-3 py-1.5"
              />
              <span>đến Điều:</span>
              <input
                type="number"
                min={1}
                value={form.article_end}
                onChange={(e) => setForm({ ...form, article_end: Number(e.target.value) })}
                className="w-24 border rounded-lg px-3 py-1.5"
              />
            </div>
          )}

          {form.detail_mode === 'chapters' && (
            <div className="flex items-center gap-3 text-sm">
              <span>Các Chương (cách nhau dấu phẩy, vd: I, II, III):</span>
              <input
                value={form.selected_chapters_str}
                onChange={(e) => setForm({ ...form, selected_chapters_str: e.target.value })}
                className="w-48 border rounded-lg px-3 py-1.5"
              />
            </div>
          )}
        </div>

        {/* 4. Pipeline & Output Formats */}
        <div className="border-t pt-4 grid md:grid-cols-2 gap-6">
          <div className="space-y-2">
            <label className="text-xs font-semibold text-slate-600 uppercase block">Tùy chọn Pipeline</label>
            {[
              { key: 'do_clean', label: 'Làm sạch văn bản & chuẩn hóa Unicode' },
              { key: 'do_label_rule', label: 'Gán nhãn tự động (Rule-based / từ điển)' },
              { key: 'do_label_llm', label: 'Gán nhãn nâng cao bằng Claude LLM (cần API key)' },
              { key: 'do_index', label: 'Tạo Chunk & cập nhật chỉ mục RAG' },
              { key: 'overwrite', label: 'Ghi đè văn bản đã crawl trước đó' },
            ].map((item) => (
              <label key={item.key} className="flex items-center gap-2 text-sm cursor-pointer">
                <input
                  type="checkbox"
                  checked={(form as any)[item.key]}
                  onChange={(e) => setForm({ ...form, [item.key]: e.target.checked })}
                />
                <span>{item.label}</span>
              </label>
            ))}
          </div>

          <div className="space-y-3">
            <label className="text-xs font-semibold text-slate-600 uppercase block">
              Xuất file tự động sau khi crawl (tùy chọn)
            </label>
            <div className="flex flex-wrap gap-2">
              {['json', 'csv', 'xlsx', 'docx', 'pdf'].map((fmt) => (
                <button
                  type="button"
                  key={fmt}
                  onClick={() => toggleFormat(fmt)}
                  className={`px-3 py-1.5 rounded-lg border text-xs font-semibold uppercase ${
                    form.export_formats.includes(fmt)
                      ? 'bg-emerald-50 border-emerald-500 text-emerald-700'
                      : 'bg-white border-slate-300 text-slate-600'
                  }`}
                >
                  {fmt}
                </button>
              ))}
            </div>

            <div className="pt-2 grid grid-cols-2 gap-3">
              <div>
                <label className="text-xs text-slate-500">Tốc độ (req/giây)</label>
                <input
                  type="number"
                  step="0.2"
                  min="0.2"
                  max="5"
                  value={form.rate_limit_rps}
                  onChange={(e) => setForm({ ...form, rate_limit_rps: Number(e.target.value) })}
                  className="mt-1 w-full border rounded-lg px-3 py-1.5 text-sm"
                />
              </div>
              <div>
                <label className="text-xs text-slate-500">Lịch định kỳ (Cron 5 trường)</label>
                <input
                  value={form.cron_expression}
                  onChange={(e) => setForm({ ...form, cron_expression: e.target.value })}
                  placeholder="vd: 0 2 * * *"
                  className="mt-1 w-full border rounded-lg px-3 py-1.5 text-sm"
                />
              </div>
            </div>
          </div>
        </div>

        {/* Actions */}
        <div className="border-t pt-4 flex flex-wrap justify-end gap-3">
          <button
            type="button"
            disabled={submitting}
            onClick={() => submitJob(true)}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg border border-slate-300 bg-white text-slate-700 text-sm font-medium hover:bg-slate-50"
          >
            <Clock className="w-4 h-4" /> Lên lịch định kỳ
          </button>
          <button
            type="button"
            disabled={submitting}
            onClick={() => submitJob(false)}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-blue-600 text-white text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
          >
            <PlayCircle className="w-4 h-4" />
            {submitting ? 'Đang khởi chạy...' : 'Chạy ngay'}
          </button>
        </div>
      </div>
    </div>
  )
}
