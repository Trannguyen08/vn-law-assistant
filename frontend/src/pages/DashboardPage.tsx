import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import {
  Activity,
  BookOpen,
  CheckCircle2,
  Clock,
  Cpu,
  Database,
  FileText,
  Play,
  PlayCircle,
  RefreshCw,
  Save,
  ShieldAlert,
  Sparkles,
  Tag,
  ThumbsUp,
  Users,
  Zap,
} from 'lucide-react'
import { apiFetch } from '../api/client'
import PaginationBar from '../components/PaginationBar'

const COLORS = ['#2563eb', '#4f46e5', '#0ea5e9', '#10b981', '#f59e0b', '#8b5cf6', '#ec4899', '#64748b']

const FEATURE_META: Record<string, { label: string; badge: string }> = {
  chat: { label: 'Hỏi đáp AI', badge: 'bg-blue-50 text-blue-700 border-blue-200' },
  legal_updates: { label: 'Bản tin mới', badge: 'bg-sky-50 text-sky-700 border-sky-200' },
  diff: { label: 'So sánh Luật', badge: 'bg-indigo-50 text-indigo-700 border-indigo-200' },
  contract_scan: { label: 'Quét Hợp đồng', badge: 'bg-rose-50 text-rose-700 border-rose-200' },
  calculator: { label: 'Tính toán', badge: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  form_docx: { label: 'Tạo Đơn DOCX', badge: 'bg-amber-50 text-amber-800 border-amber-200' },
}

const CRON_PRESETS = [
  { label: '02:00 sáng mỗi ngày (Khuyên dùng)', value: '0 2 * * *' },
  { label: 'Mỗi 12 giờ (02:00 & 14:00)', value: '0 2,14 * * *' },
  { label: '03:00 sáng mỗi Chủ nhật', value: '0 3 * * 0' },
  { label: '01:00 sáng mỗi thứ Hai & thứ Năm', value: '0 1 * * 1,4' },
]

function fmtTime(iso: string | null | undefined): string {
  if (!iso) return 'Chưa có'
  try {
    return new Date(iso).toLocaleString('vi-VN', {
      hour: '2-digit',
      minute: '2-digit',
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
    })
  } catch {
    return iso
  }
}

export default function DashboardPage() {
  const [data, setData] = useState<any>(null)
  const [obs, setObs] = useState<any>(null)
  const [activity, setActivity] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [seeding, setSeeding] = useState(false)
  const [error, setError] = useState('')

  // Pagination & filters for Client Activity + Crawl Jobs
  const [clientPage, setClientPage] = useState(1)
  const [clientFilter, setClientFilter] = useState('')
  const [jobsPage, setJobsPage] = useState(1)

  // Worker Schedule state
  const [workerEnabled, setWorkerEnabled] = useState(true)
  const [workerCron, setWorkerCron] = useState('0 2 * * *')
  const [workerMaxDocs, setWorkerMaxDocs] = useState(15)
  const [workerMode, setWorkerMode] = useState<'scheduled_cron' | 'external_webhook_only'>('scheduled_cron')
  const [savingWorker, setSavingWorker] = useState(false)
  const [triggeringWorker, setTriggeringWorker] = useState(false)
  const [workerNotice, setWorkerNotice] = useState('')

  const navigate = useNavigate()

  const loadSummary = async (checkSources = false) => {
    setLoading(true)
    setError('')
    try {
      const [res, obsRes] = await Promise.all([
        apiFetch(`/api/dashboard/summary?check_sources=${checkSources}`),
        apiFetch('/api/admin/observability').catch(() => null),
      ])
      setData(res)
      if (obsRes) setObs(obsRes)
    } catch (e: any) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  const loadActivity = async (cPage = clientPage, jPage = jobsPage, filter = clientFilter) => {
    try {
      const params = new URLSearchParams({
        page: String(cPage),
        page_size: '6',
        jobs_page: String(jPage),
        jobs_page_size: '6',
      })
      if (filter) params.set('event_type', filter)
      const act = await apiFetch<any>(`/api/dashboard/activity?${params.toString()}`)
      setActivity(act)
      if (act?.worker?.config) {
        setWorkerEnabled(Boolean(act.worker.config.enabled))
        setWorkerCron(act.worker.config.cron_expression || '0 2 * * *')
        setWorkerMaxDocs(Number(act.worker.config.max_docs || 15))
        setWorkerMode(act.worker.config.mode || 'scheduled_cron')
      }
    } catch {
      // non-blocking
    }
  }

  useEffect(() => {
    loadSummary(false)
  }, [])

  useEffect(() => {
    loadActivity(clientPage, jobsPage, clientFilter)
  }, [clientPage, jobsPage, clientFilter])

  const saveWorkerSchedule = async () => {
    setSavingWorker(true)
    setWorkerNotice('')
    try {
      const res = await apiFetch<any>('/api/worker/schedule', {
        method: 'PUT',
        body: JSON.stringify({
          enabled: workerEnabled,
          cron_expression: workerCron,
          max_docs: workerMaxDocs,
          mode: workerMode,
        }),
      })
      setActivity((prev: any) => (prev ? { ...prev, worker: res.status } : prev))
      setWorkerNotice('Đã lưu cấu hình Worker đồng bộ định kỳ (không chạy 24/24).')
    } catch (e: any) {
      setWorkerNotice(`Lỗi: ${e.message}`)
    } finally {
      setSavingWorker(false)
    }
  }

  const triggerWorkerNow = async () => {
    setTriggeringWorker(true)
    setWorkerNotice('')
    try {
      const res = await apiFetch<any>(`/api/worker/run-now?trigger=admin_dashboard&max_docs=${workerMaxDocs}`, {
        method: 'POST',
      })
      setWorkerNotice(res.message || 'Đã kích hoạt Worker đồng bộ văn bản mới.')
      setTimeout(() => loadActivity(clientPage, 1, clientFilter), 1500)
    } catch (e: any) {
      setWorkerNotice(`Lỗi: ${e.message}`)
    } finally {
      setTriggeringWorker(false)
    }
  }

  const runDemoSeed = async () => {
    setSeeding(true)
    try {
      const job = await apiFetch<any>('/api/jobs', {
        method: 'POST',
        body: JSON.stringify({
          loai_job: 'demo_seed',
          ten_job: 'Nạp 7 bộ luật mẫu offline',
          overwrite: true,
        }),
      })
      navigate(`/admin/jobs?jobId=${job.id}`)
    } catch (e: any) {
      alert(e.message)
    } finally {
      setSeeding(false)
    }
  }

  if (loading && !data) {
    return <div className="p-10 text-center text-slate-500">Đang tải thống kê Dashboard...</div>
  }

  if (error) {
    return (
      <div className="p-6 bg-red-50 border border-red-200 rounded-2xl text-red-700 text-sm">
        Không thể tải Dashboard: {error}. Vui lòng kiểm tra Admin Token ở góc trái dưới.
      </div>
    )
  }

  const totals = data?.totals || {}
  const charts = data?.charts || {}
  const clientAct = activity?.client
  const crawlAct = activity?.crawl
  const worker = activity?.worker

  return (
    <div className="space-y-6">
      {/* Top Action Bar */}
      <div className="flex flex-wrap items-center justify-between gap-4 bg-white rounded-2xl border border-slate-200/90 p-5 shadow-sm">
        <div>
          <h1 className="text-xl font-extrabold text-slate-900 tracking-tight">Trung tâm Điều hành LegalVN</h1>
          <p className="text-xs sm:text-sm text-slate-500 mt-0.5">
            Giám sát kho dữ liệu pháp luật, hoạt động người dùng trên Client và Worker Crawl gia tăng theo lịch.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={runDemoSeed}
            disabled={seeding}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700 disabled:opacity-50 shadow-sm transition"
          >
            <Sparkles className="w-3.5 h-3.5" />
            {seeding ? 'Đang nạp...' : 'Nạp 7 luật mẫu'}
          </button>
          <Link
            to="/admin/create-job"
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-blue-600 text-white text-xs font-semibold hover:bg-blue-700 shadow-sm shadow-blue-600/20 transition"
          >
            <PlayCircle className="w-3.5 h-3.5" />
            Tạo Job Crawl
          </Link>
          <button
            onClick={() => {
              loadSummary(true)
              loadActivity(clientPage, jobsPage, clientFilter)
            }}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 bg-white text-slate-700 text-xs font-semibold hover:bg-slate-50 transition"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Làm mới & Kiểm tra nguồn
          </button>
        </div>
      </div>

      {/* 5 Executive KPI Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
        {[
          {
            label: 'Văn bản đã crawl',
            value: (totals.documents ?? 0).toLocaleString('vi-VN'),
            sub: `/ ${(totals.catalog ?? 0).toLocaleString('vi-VN')} danh mục`,
            icon: FileText,
            color: 'text-blue-600 bg-blue-50 border-blue-100',
          },
          {
            label: 'Tổng số Điều luật',
            value: (totals.articles ?? 0).toLocaleString('vi-VN'),
            sub: `${(totals.chunks ?? 0).toLocaleString('vi-VN')} chunks RAG`,
            icon: BookOpen,
            color: 'text-indigo-600 bg-indigo-50 border-indigo-100',
          },
          {
            label: 'Hoạt động Client',
            value: (clientAct?.total_actions ?? obs?.queries?.total ?? 0).toLocaleString('vi-VN'),
            sub: `${obs?.queries?.avg_latency_ms ?? 0} ms phản hồi TB`,
            icon: Users,
            color: 'text-sky-600 bg-sky-50 border-sky-100',
          },
          {
            label: 'Chất lượng dữ liệu',
            value: `${totals.avg_quality ?? 0}/100`,
            sub: `${(totals.labels ?? 0).toLocaleString('vi-VN')} nhãn pháp lý`,
            icon: CheckCircle2,
            color: 'text-emerald-600 bg-emerald-50 border-emerald-100',
          },
          {
            label: 'Job Crawl đã chạy',
            value: (crawlAct?.total_jobs ?? 0).toLocaleString('vi-VN'),
            sub: `${crawlAct?.by_status?.done ?? 0} xong • ${crawlAct?.by_status?.failed ?? 0} lỗi`,
            icon: Database,
            color: 'text-amber-600 bg-amber-50 border-amber-100',
          },
        ].map((card, i) => {
          const Icon = card.icon
          return (
            <div key={i} className="bg-white rounded-2xl border border-slate-200/90 p-4 shadow-sm hover:shadow-md transition">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-slate-500">{card.label}</span>
                <span className={`p-2 rounded-xl border ${card.color}`}>
                  <Icon className="w-4 h-4" />
                </span>
              </div>
              <div className="mt-2.5 text-2xl font-extrabold text-slate-900 tracking-tight">{card.value}</div>
              <div className="text-[11px] text-slate-400 mt-0.5 truncate">{card.sub}</div>
            </div>
          )
        })}
      </div>

      {/* Production Zero-Idle Incremental Worker Control Panel */}
      <section className="bg-white rounded-2xl border border-blue-200/80 shadow-sm overflow-hidden">
        <div className="px-5 py-4 bg-gradient-to-r from-blue-600 to-indigo-700 text-white flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-white/15 flex items-center justify-center">
              <Cpu className="w-5 h-5 text-white" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-sm sm:text-base font-bold">Worker Crawl Gia Tăng (Zero-Idle Production)</h2>
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase ${
                    worker?.is_running ? 'bg-amber-400 text-slate-900' : 'bg-emerald-400/20 text-emerald-100 border border-emerald-300/30'
                  }`}
                >
                  {worker?.is_running ? 'Đang đồng bộ...' : 'Đang ngủ (0% CPU)'}
                </span>
              </div>
              <p className="text-[11px] text-blue-100 mt-0.5">
                Không chạy tiến trình 24/24 — chỉ thức dậy theo lịch Cron hoặc Webhook, quét riêng văn bản mới rồi tự thoát.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={triggerWorkerNow}
            disabled={triggeringWorker || worker?.is_running}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-white text-blue-700 hover:bg-blue-50 text-xs font-bold shadow-sm disabled:opacity-50 transition"
          >
            <Zap className="w-3.5 h-3.5" />
            {triggeringWorker || worker?.is_running ? 'Đang đồng bộ...' : 'Đồng bộ văn bản mới ngay'}
          </button>
        </div>

        <div className="p-5 grid lg:grid-cols-12 gap-5 items-center">
          <div className="lg:col-span-5 space-y-2 text-xs">
            <div className="grid grid-cols-2 gap-2.5">
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/80">
                <div className="text-slate-400 font-medium flex items-center gap-1">
                  <Clock className="w-3.5 h-3.5" /> Lần đồng bộ gần nhất
                </div>
                <div className="font-bold text-slate-800 mt-1">{fmtTime(worker?.last_sync_at)}</div>
              </div>
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/80">
                <div className="text-slate-400 font-medium flex items-center gap-1">
                  <Play className="w-3.5 h-3.5" /> Lịch chạy kế tiếp
                </div>
                <div className="font-bold text-blue-700 mt-1">
                  {workerMode === 'external_webhook_only' ? 'Chờ External Cron' : fmtTime(worker?.next_run_at)}
                </div>
              </div>
            </div>
            {worker?.last_result && (
              <div className="p-2.5 rounded-xl bg-emerald-50/70 border border-emerald-200/80 text-emerald-900 flex flex-wrap items-center justify-between gap-2">
                <span>
                  Đợt gần nhất (#{worker.last_result.job_id}): <strong>+{worker.last_result.ok} mới</strong> •{' '}
                  {worker.last_result.skipped} đã có • {worker.last_result.error} lỗi
                </span>
                <span className="text-[11px] text-emerald-700 font-mono">{worker.last_result.duration_sec}s</span>
              </div>
            )}
            <div className="text-[11px] text-slate-500">
              CLI Production Cron:{' '}
              <code className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700">
                python -m app.workers.incremental_crawl_worker
              </code>
            </div>
          </div>

          <div className="lg:col-span-7 grid sm:grid-cols-12 gap-3 items-end">
            <div className="sm:col-span-4">
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">Chế độ vận hành</label>
              <select
                value={workerMode}
                onChange={(e) => setWorkerMode(e.target.value as any)}
                className="w-full border border-slate-200 rounded-xl px-3 py-2 text-xs bg-white"
              >
                <option value="scheduled_cron">APScheduler Cron (nội bộ)</option>
                <option value="external_webhook_only">External Cron / GitHub Actions</option>
              </select>
            </div>
            <div className="sm:col-span-4">
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">Lịch chạy định kỳ (Cron)</label>
              <select
                value={workerCron}
                onChange={(e) => setWorkerCron(e.target.value)}
                disabled={workerMode !== 'scheduled_cron'}
                className="w-full border border-slate-200 rounded-xl px-3 py-2 text-xs bg-white disabled:bg-slate-100"
              >
                {CRON_PRESETS.map((p) => (
                  <option key={p.value} value={p.value}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="sm:col-span-2">
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">Tối đa/đợt</label>
              <input
                type="number"
                min={1}
                max={200}
                value={workerMaxDocs}
                onChange={(e) => setWorkerMaxDocs(Math.max(1, Number(e.target.value || 15)))}
                className="w-full border border-slate-200 rounded-xl px-3 py-2 text-xs font-mono"
              />
            </div>
            <div className="sm:col-span-2">
              <button
                type="button"
                onClick={saveWorkerSchedule}
                disabled={savingWorker}
                className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold transition"
              >
                <Save className="w-3.5 h-3.5" />
                Lưu
              </button>
            </div>
            <div className="sm:col-span-12 flex flex-wrap items-center justify-between gap-2 pt-1">
              <label className="inline-flex items-center gap-2 text-xs text-slate-700 font-medium">
                <input
                  type="checkbox"
                  checked={workerEnabled}
                  onChange={(e) => setWorkerEnabled(e.target.checked)}
                />
                Bật tự động cập nhật văn bản pháp luật mới theo lịch
              </label>
              {workerNotice && <span className="text-xs font-medium text-blue-700">{workerNotice}</span>}
            </div>
          </div>
        </div>
      </section>

      {/* 2-Column Live Activity Dashboards: Client Activity & Crawl Activity (cả hai đều có phân trang) */}
      <div className="grid lg:grid-cols-2 gap-6">
        {/* Panel 1: Hoạt động trên Client */}
        <section className="bg-white rounded-2xl border border-slate-200/90 p-5 shadow-sm flex flex-col justify-between gap-4">
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="font-bold text-slate-900 flex items-center gap-2 text-sm sm:text-base">
                  <Users className="w-4 h-4 text-blue-600" />
                  Hoạt động của Hệ thống trên Client
                </h2>
                <p className="text-xs text-slate-500">Hỏi đáp AI, Bản tin mới, So sánh luật, Quét hợp đồng, Tính toán & Đơn từ</p>
              </div>
              <select
                value={clientFilter}
                onChange={(e) => {
                  setClientFilter(e.target.value)
                  setClientPage(1)
                }}
                className="border border-slate-200 rounded-xl px-2.5 py-1.5 text-xs bg-slate-50"
              >
                <option value="">Tất cả tính năng</option>
                {Object.entries(FEATURE_META).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v.label}
                  </option>
                ))}
              </select>
            </div>

            {/* Feature counters strip */}
            <div className="grid grid-cols-3 sm:grid-cols-6 gap-2">
              {Object.entries(FEATURE_META).map(([key, meta]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => {
                    setClientFilter((cur) => (cur === key ? '' : key))
                    setClientPage(1)
                  }}
                  className={`p-2 rounded-xl border text-center transition ${
                    clientFilter === key
                      ? 'border-blue-500 bg-blue-50/70'
                      : 'border-slate-200/80 bg-slate-50/60 hover:bg-slate-100/70'
                  }`}
                >
                  <div className="text-sm font-extrabold text-slate-900">
                    {(clientAct?.by_feature?.[key] ?? 0).toLocaleString('vi-VN')}
                  </div>
                  <div className="text-[10px] text-slate-500 truncate">{meta.label}</div>
                </button>
              ))}
            </div>

            {/* Paginated Client Events List */}
            <div className="divide-y divide-slate-100 border border-slate-200/80 rounded-xl overflow-hidden">
              {(clientAct?.events || []).length === 0 ? (
                <div className="p-8 text-center text-xs text-slate-400">Chưa có hoạt động nào trên Client.</div>
              ) : (
                (clientAct?.events || []).map((ev: any) => {
                  const meta = FEATURE_META[ev.event_type] || {
                    label: ev.event_type,
                    badge: 'bg-slate-100 text-slate-700 border-slate-200',
                  }
                  return (
                    <div key={ev.id} className="px-3.5 py-2.5 flex items-center justify-between gap-3 hover:bg-slate-50/80">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className={`px-2 py-0.5 rounded-md text-[10px] font-semibold border shrink-0 ${meta.badge}`}>
                            {meta.label}
                          </span>
                          <span className="text-xs font-medium text-slate-800 truncate">{ev.summary}</span>
                        </div>
                        <div className="text-[10px] text-slate-400 mt-0.5">
                          {fmtTime(ev.created_at)}
                          {ev.latency_ms > 0 ? ` • ${ev.latency_ms} ms` : ''}
                        </div>
                      </div>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-semibold shrink-0 ${
                          ev.status === 'ok'
                            ? 'bg-emerald-50 text-emerald-700'
                            : ev.status === 'blocked'
                              ? 'bg-red-50 text-red-700'
                              : 'bg-amber-50 text-amber-700'
                        }`}
                      >
                        {ev.status === 'ok' ? 'OK' : ev.status}
                      </span>
                    </div>
                  )
                })
              )}
            </div>
          </div>

          <PaginationBar
            page={clientAct?.page || 1}
            totalPages={clientAct?.total_pages || 1}
            totalItems={clientAct?.total || 0}
            pageSize={clientAct?.page_size || 6}
            itemLabel="hoạt động"
            onPageChange={setClientPage}
          />
        </section>

        {/* Panel 2: Hoạt động chức năng Crawl */}
        <section className="bg-white rounded-2xl border border-slate-200/90 p-5 shadow-sm flex flex-col justify-between gap-4">
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="font-bold text-slate-900 flex items-center gap-2 text-sm sm:text-base">
                  <Activity className="w-4 h-4 text-indigo-600" />
                  Hoạt động Chức năng Crawl & Đồng bộ
                </h2>
                <p className="text-xs text-slate-500">Theo dõi các Job crawl thủ công và Worker gia tăng định kỳ</p>
              </div>
              <Link to="/admin/jobs" className="text-xs font-semibold text-blue-600 hover:underline">
                Xem chi tiết SSE →
              </Link>
            </div>

            <div className="divide-y divide-slate-100 border border-slate-200/80 rounded-xl overflow-hidden">
              {(crawlAct?.jobs || []).length === 0 ? (
                <div className="p-8 text-center text-xs text-slate-400">Chưa có Job Crawl nào.</div>
              ) : (
                (crawlAct?.jobs || []).map((j: any) => (
                  <Link
                    key={j.id}
                    to={`/admin/jobs?jobId=${j.id}`}
                    className="block px-3.5 py-2.5 hover:bg-slate-50/90 transition"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-bold text-slate-800 truncate">
                          #{j.id} — {j.ten_job || j.loai_job}
                        </div>
                        <div className="text-[10px] text-slate-400 mt-0.5">
                          {j.loai_job} • {fmtTime(j.created_at)} • OK: {j.so_van_ban_ok} | Lỗi: {j.so_van_ban_loi}
                        </div>
                      </div>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold shrink-0 ${
                          j.trang_thai === 'done'
                            ? 'bg-emerald-50 text-emerald-700'
                            : j.trang_thai === 'running'
                              ? 'bg-blue-50 text-blue-700'
                              : j.trang_thai === 'failed'
                                ? 'bg-red-50 text-red-700'
                                : 'bg-slate-100 text-slate-600'
                        }`}
                      >
                        {j.trang_thai} ({j.tien_do}%)
                      </span>
                    </div>
                    <div className="w-full h-1.5 bg-slate-100 rounded-full overflow-hidden mt-2">
                      <div
                        className={`h-full rounded-full transition-all ${
                          j.trang_thai === 'failed' ? 'bg-red-500' : j.trang_thai === 'done' ? 'bg-emerald-500' : 'bg-blue-600'
                        }`}
                        style={{ width: `${Math.min(100, Math.max(0, j.tien_do || 0))}%` }}
                      />
                    </div>
                  </Link>
                ))
              )}
            </div>
          </div>

          <PaginationBar
            page={crawlAct?.page || 1}
            totalPages={crawlAct?.total_pages || 1}
            totalItems={crawlAct?.total || 0}
            pageSize={crawlAct?.page_size || 6}
            itemLabel="job crawl"
            onPageChange={setJobsPage}
          />
        </section>
      </div>

      {/* Charts: Lĩnh vực & Loại văn bản */}
      <div className="grid lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-2xl border border-slate-200/90 p-5 shadow-sm">
          <h2 className="font-bold text-slate-800 text-sm sm:text-base mb-4">Phân bố Văn bản theo Lĩnh vực</h2>
          {(charts.by_domain || []).length === 0 ? (
            <div className="h-64 flex items-center justify-center text-slate-400 text-sm">Chưa có dữ liệu.</div>
          ) : (
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={charts.by_domain} margin={{ top: 5, right: 10, left: -10, bottom: 45 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                <XAxis dataKey="name" angle={-25} textAnchor="end" interval={0} tick={{ fontSize: 11 }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="value" name="Số văn bản" fill="#2563eb" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>

        <div className="bg-white rounded-2xl border border-slate-200/90 p-5 shadow-sm">
          <h2 className="font-bold text-slate-800 text-sm sm:text-base mb-4">Cơ cấu theo Loại văn bản</h2>
          {(charts.by_type || []).length === 0 ? (
            <div className="h-64 flex items-center justify-center text-slate-400 text-sm">Chưa có dữ liệu.</div>
          ) : (
            <ResponsiveContainer width="100%" height={260}>
              <PieChart>
                <Pie data={charts.by_type} dataKey="value" nameKey="name" cx="50%" cy="50%" outerRadius={88} label>
                  {(charts.by_type || []).map((_: any, idx: number) => (
                    <Cell key={idx} fill={COLORS[idx % COLORS.length]} />
                  ))}
                </Pie>
                <Tooltip />
              </PieChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>

      {/* RAG Observability & Source Health */}
      <div className="grid lg:grid-cols-2 gap-6">
        {obs && (
          <div className="bg-white rounded-2xl border border-slate-200/90 p-5 shadow-sm space-y-4">
            <h2 className="font-bold text-slate-800 text-sm sm:text-base flex items-center gap-2">
              <ShieldAlert className="w-4 h-4 text-blue-600" />
              Giám sát Chất lượng & Bảo mật RAG
            </h2>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/80">
                <div className="text-[11px] text-slate-500">Tổng truy vấn AI</div>
                <div className="text-lg font-extrabold text-slate-900 mt-0.5">{obs.queries?.total ?? 0}</div>
              </div>
              <div className="p-3 rounded-xl bg-emerald-50/70 border border-emerald-200/80">
                <div className="text-[11px] text-emerald-700 flex items-center gap-1">
                  <ThumbsUp className="w-3 h-3" /> Hài lòng
                </div>
                <div className="text-lg font-extrabold text-emerald-800 mt-0.5">
                  {Math.round((obs.feedback?.satisfaction_rate ?? 1) * 100)}%
                </div>
              </div>
              <div className="p-3 rounded-xl bg-amber-50/70 border border-amber-200/80">
                <div className="text-[11px] text-amber-800">Che PII</div>
                <div className="text-lg font-extrabold text-amber-900 mt-0.5">{obs.queries?.pii_redacted_count ?? 0}</div>
              </div>
              <div className="p-3 rounded-xl bg-rose-50/70 border border-rose-200/80">
                <div className="text-[11px] text-rose-700">Chặn Injection</div>
                <div className="text-lg font-extrabold text-rose-800 mt-0.5">{obs.queries?.blocked_injection_count ?? 0}</div>
              </div>
            </div>
          </div>
        )}

        <div className="bg-white rounded-2xl border border-slate-200/90 p-5 shadow-sm space-y-3">
          <h2 className="font-bold text-slate-800 text-sm sm:text-base flex items-center gap-2">
            <Tag className="w-4 h-4 text-emerald-600" />
            Trạng thái Nguồn Crawl Chính thống
          </h2>
          <div className="grid sm:grid-cols-2 gap-3">
            {(data?.sources || []).map((s: any) => (
              <div key={s.name} className="p-3 rounded-xl border border-slate-200/80 bg-slate-50/60 flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-xs font-bold text-slate-800 truncate">{s.label || s.name}</div>
                  <div className="text-[11px] text-slate-400 truncate">{s.base_url}</div>
                </div>
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] font-bold shrink-0 ${
                    s.online ? 'bg-emerald-100 text-emerald-700' : 'bg-red-100 text-red-700'
                  }`}
                >
                  {s.online ? 'Online' : 'Offline'}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
