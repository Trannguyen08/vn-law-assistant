import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Download,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  StopCircle,
  Terminal,
} from 'lucide-react'
import { apiFetch, downloadExportUrl, jobStreamUrl } from '../api/client'

const STATUS_STYLE: Record<string, string> = {
  pending: 'bg-slate-100 text-slate-700',
  running: 'bg-blue-100 text-blue-700',
  paused: 'bg-amber-100 text-amber-800',
  done: 'bg-emerald-100 text-emerald-700',
  failed: 'bg-red-100 text-red-700',
  cancelled: 'bg-slate-200 text-slate-600',
}

export default function JobsPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const [jobs, setJobs] = useState<any[]>([])
  const [selectedJob, setSelectedJob] = useState<any>(null)
  const esRef = useRef<EventSource | null>(null)
  const logEndRef = useRef<HTMLDivElement>(null)

  const activeJobId = Number(searchParams.get('jobId') || 0)

  const loadJobs = async () => {
    const list = await apiFetch<any[]>('/api/jobs')
    setJobs(list)
    if (activeJobId) {
      const found = list.find((j) => j.id === activeJobId)
      if (found) setSelectedJob(found)
    } else if (list.length > 0 && !selectedJob) {
      setSelectedJob(list[0])
    }
  }

  useEffect(() => {
    loadJobs()
  }, [activeJobId])

  // Kết nối SSE realtime khi job đang pending/running/paused
  useEffect(() => {
    if (esRef.current) {
      esRef.current.close()
      esRef.current = null
    }
    if (!selectedJob) return
    if (!['pending', 'running', 'paused'].includes(selectedJob.trang_thai)) return

    const es = new EventSource(jobStreamUrl(selectedJob.id))
    esRef.current = es
    es.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data)
        if (data.error) return
        setSelectedJob((prev: any) => (prev && prev.id === data.id ? { ...prev, ...data } : prev))
        setJobs((prev) => prev.map((j) => (j.id === data.id ? { ...j, ...data } : j)))
        if (['done', 'failed', 'cancelled'].includes(data.trang_thai)) {
          es.close()
        }
      } catch {
        // ignore
      }
    }
    es.onerror = () => {
      es.close()
    }
    return () => {
      es.close()
    }
  }, [selectedJob?.id, selectedJob?.trang_thai])

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [selectedJob?.log])

  const selectJob = (job: any) => {
    setSelectedJob(job)
    setSearchParams({ jobId: String(job.id) })
  }

  const actionJob = async (id: number, action: 'cancel' | 'pause' | 'retry-failed') => {
    try {
      const res = await apiFetch(`/api/jobs/${id}/${action}`, { method: 'POST' })
      await loadJobs()
      if (action === 'retry-failed') {
        selectJob(res)
      } else {
        setSelectedJob(res)
      }
    } catch (e: any) {
      alert(e.message)
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Giám sát Job</h1>
          <p className="text-sm text-slate-500">Theo dõi tiến độ, log realtime (SSE), tạm dừng, hủy hoặc chạy lại mục lỗi.</p>
        </div>
        <button
          onClick={loadJobs}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border bg-white text-sm text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="w-4 h-4" /> Làm mới
        </button>
      </div>

      <div className="grid lg:grid-cols-3 gap-6">
        {/* Danh sách Job */}
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="p-3.5 border-b bg-slate-50 font-semibold text-sm text-slate-700">
            Danh sách Job ({jobs.length})
          </div>
          <div className="divide-y divide-slate-100 max-h-[640px] overflow-y-auto">
            {jobs.length === 0 ? (
              <div className="p-6 text-center text-sm text-slate-400">Chưa có Job nào.</div>
            ) : (
              jobs.map((j) => (
                <button
                  key={j.id}
                  onClick={() => selectJob(j)}
                  className={`w-full text-left p-3.5 hover:bg-slate-50 transition ${
                    selectedJob?.id === j.id ? 'bg-blue-50/70 border-l-4 border-blue-600' : ''
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-sm text-slate-900 truncate">
                      #{j.id} {j.ten_job}
                    </span>
                    <span className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${STATUS_STYLE[j.trang_thai] || 'bg-slate-100'}`}>
                      {j.trang_thai}
                    </span>
                  </div>
                  <div className="mt-2 w-full bg-slate-200 h-1.5 rounded-full overflow-hidden">
                    <div className="bg-blue-600 h-full transition-all" style={{ width: `${j.tien_do || 0}%` }} />
                  </div>
                  <div className="mt-1.5 flex justify-between text-xs text-slate-500">
                    <span>{j.tien_do}%</span>
                    <span>OK: {j.so_van_ban_ok} | Lỗi: {j.so_van_ban_loi}</span>
                  </div>
                </button>
              ))
            )}
          </div>
        </div>

        {/* Chi tiết Job */}
        <div className="lg:col-span-2 space-y-4">
          {!selectedJob ? (
            <div className="bg-white rounded-xl border border-slate-200 p-10 text-center text-slate-400">
              Chọn một Job bên trái để xem tiến độ và log realtime.
            </div>
          ) : (
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-3 border-b pb-4">
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="text-lg font-bold text-slate-900">
                      #{selectedJob.id} — {selectedJob.ten_job}
                    </h2>
                    <span className={`px-2.5 py-0.5 rounded-full text-xs font-medium ${STATUS_STYLE[selectedJob.trang_thai]}`}>
                      {selectedJob.trang_thai}
                    </span>
                  </div>
                  <p className="text-xs text-slate-500 mt-1">
                    Loại: {selectedJob.loai_job} • Tổng: {selectedJob.tong_so} • Thành công: {selectedJob.so_van_ban_ok} • Lỗi: {selectedJob.so_van_ban_loi}
                  </p>
                </div>

                <div className="flex flex-wrap gap-2">
                  {['running', 'paused'].includes(selectedJob.trang_thai) && (
                    <button
                      onClick={() => actionJob(selectedJob.id, 'pause')}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border text-xs font-medium hover:bg-slate-50"
                    >
                      {selectedJob.trang_thai === 'paused' ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
                      {selectedJob.trang_thai === 'paused' ? 'Tiếp tục' : 'Tạm dừng'}
                    </button>
                  )}
                  {['pending', 'running', 'paused'].includes(selectedJob.trang_thai) && (
                    <button
                      onClick={() => actionJob(selectedJob.id, 'cancel')}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-red-50 text-red-700 border border-red-200 text-xs font-medium hover:bg-red-100"
                    >
                      <StopCircle className="w-3.5 h-3.5" /> Hủy Job
                    </button>
                  )}
                  {(selectedJob.failed_items || []).length > 0 && (
                    <button
                      onClick={() => actionJob(selectedJob.id, 'retry-failed')}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-amber-50 text-amber-800 border border-amber-200 text-xs font-medium hover:bg-amber-100"
                    >
                      <RotateCcw className="w-3.5 h-3.5" /> Chạy lại {selectedJob.failed_items.length} mục lỗi
                    </button>
                  )}
                </div>
              </div>

              {/* Progress Bar */}
              <div>
                <div className="flex justify-between text-xs font-medium text-slate-600 mb-1">
                  <span>Tiến độ thực thi</span>
                  <span>{selectedJob.tien_do}%</span>
                </div>
                <div className="w-full bg-slate-200 h-2.5 rounded-full overflow-hidden">
                  <div className="bg-blue-600 h-full transition-all" style={{ width: `${selectedJob.tien_do}%` }} />
                </div>
              </div>

              {/* Exported Files */}
              {(selectedJob.export_files || []).length > 0 && (
                <div className="bg-emerald-50 border border-emerald-200 rounded-lg p-3">
                  <div className="text-xs font-semibold text-emerald-800 mb-2">File đã xuất tự động:</div>
                  <div className="flex flex-wrap gap-2">
                    {selectedJob.export_files.map((ef: any) => (
                      <a
                        key={ef.export_id}
                        href={downloadExportUrl(ef.export_id)}
                        className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-white border border-emerald-300 text-emerald-700 text-xs font-medium hover:bg-emerald-100"
                      >
                        <Download className="w-3.5 h-3.5" />
                        {ef.filename}
                      </a>
                    ))}
                  </div>
                </div>
              )}

              {/* Log Terminal */}
              <div>
                <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-600 mb-1.5">
                  <Terminal className="w-3.5 h-3.5" /> Log realtime
                </div>
                <pre className="bg-slate-950 text-emerald-300 text-xs p-4 rounded-xl h-72 overflow-auto font-mono whitespace-pre-wrap">
                  {selectedJob.log || 'Đang chờ log...'}
                  <div ref={logEndRef} />
                </pre>
              </div>

              {/* Failed Items */}
              {(selectedJob.failed_items || []).length > 0 && (
                <div>
                  <div className="text-xs font-semibold text-red-700 mb-1.5">
                    Chi tiết mục lỗi ({selectedJob.failed_items.length}):
                  </div>
                  <div className="border border-red-200 rounded-lg divide-y divide-red-100 max-h-40 overflow-auto">
                    {selectedJob.failed_items.map((fi: any, idx: number) => (
                      <div key={idx} className="p-2.5 text-xs flex justify-between gap-4">
                        <span className="font-medium text-slate-800">{fi.ten}</span>
                        <span className="text-red-600">{fi.error}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
