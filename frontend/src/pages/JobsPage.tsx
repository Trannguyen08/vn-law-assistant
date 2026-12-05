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
import { apiFetch, downloadExportFile, jobStreamUrl } from '../api/client'
import PaginationBar from '../components/PaginationBar'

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
  const [jobsPage, setJobsPage] = useState(1)
  const JOBS_PAGE_SIZE = 8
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
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Giám sát Job</h1>
          <p className="text-sm text-slate-500">Theo dõi tiến độ, log realtime (SSE), tạm dừng, hủy hoặc chạy lại mục lỗi.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5 flex-1 justify-end min-w-[280px]">
          <select
            value={selectedJob?.id || ''}
            onChange={(e) => {
              const found = jobs.find((j) => j.id === Number(e.target.value))
              if (found) selectJob(found)
            }}
            className="border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white text-slate-800 max-w-xl w-full sm:w-auto sm:min-w-[360px] shadow-sm"
          >
            {jobs.length === 0 ? (
              <option value="">Chưa có Job nào</option>
            ) : (
              jobs.map((j) => (
                <option key={j.id} value={j.id}>
                  #{j.id} — {j.ten_job} [{j.trang_thai} | {j.tien_do}% | OK:{j.so_van_ban_ok} Lỗi:{j.so_van_ban_loi}]
                </option>
              ))
            )}
          </select>
          <button
            onClick={loadJobs}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border bg-white text-sm text-slate-700 hover:bg-slate-50 shrink-0"
          >
            <RefreshCw className="w-4 h-4" /> Làm mới
          </button>
        </div>
      </div>

      {/* Bảng danh sách Job có phân trang */}
      {jobs.length > 0 && (
        <div className="bg-white rounded-2xl border border-slate-200/90 p-4 shadow-sm space-y-3">
          <div className="text-xs font-bold uppercase tracking-wide text-slate-500">Danh sách Job ({jobs.length})</div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-2 px-2">ID</th>
                  <th className="py-2 px-2">Tên Job</th>
                  <th className="py-2 px-2">Loại</th>
                  <th className="py-2 px-2">Tiến độ</th>
                  <th className="py-2 px-2">OK / Lỗi</th>
                  <th className="py-2 px-2">Trạng thái</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {jobs.slice((jobsPage - 1) * JOBS_PAGE_SIZE, jobsPage * JOBS_PAGE_SIZE).map((j) => (
                  <tr
                    key={j.id}
                    onClick={() => selectJob(j)}
                    className={`cursor-pointer transition ${
                      selectedJob?.id === j.id ? 'bg-blue-50/80' : 'hover:bg-slate-50'
                    }`}
                  >
                    <td className="py-2 px-2 font-mono font-bold text-slate-700">#{j.id}</td>
                    <td className="py-2 px-2 font-medium text-slate-900 max-w-xs truncate">{j.ten_job || j.loai_job}</td>
                    <td className="py-2 px-2 text-slate-500">{j.loai_job}</td>
                    <td className="py-2 px-2 font-mono">{j.tien_do}%</td>
                    <td className="py-2 px-2 font-mono">
                      <span className="text-emerald-700">{j.so_van_ban_ok}</span> / <span className="text-red-600">{j.so_van_ban_loi}</span>
                    </td>
                    <td className="py-2 px-2">
                      <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${STATUS_STYLE[j.trang_thai] || 'bg-slate-100 text-slate-700'}`}>
                        {j.trang_thai}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <PaginationBar
            page={jobsPage}
            totalPages={Math.max(1, Math.ceil(jobs.length / JOBS_PAGE_SIZE))}
            totalItems={jobs.length}
            pageSize={JOBS_PAGE_SIZE}
            itemLabel="job"
            onPageChange={setJobsPage}
          />
        </div>
      )}

      {/* Chi tiết Job — Full-width tối đa diện tích */}
      <div className="space-y-4">
        {!selectedJob ? (
          <div className="bg-white rounded-xl border border-slate-200 p-10 text-center text-slate-400">
            Chọn một Job ở ô danh sách phía trên để xem tiến độ và log realtime.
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
                      <button
                        key={ef.export_id}
                        type="button"
                        onClick={() => downloadExportFile(ef.export_id, ef.filename)}
                        className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-white border border-emerald-300 text-emerald-700 text-xs font-medium hover:bg-emerald-100"
                      >
                        <Download className="w-3.5 h-3.5" />
                        {ef.filename}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Log Terminal */}
              <div>
                <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-600 mb-1.5">
                  <Terminal className="w-3.5 h-3.5" /> Log realtime
                </div>
                <pre className="bg-slate-950 text-emerald-300 text-xs p-4 rounded-xl h-[480px] overflow-auto font-mono whitespace-pre-wrap leading-relaxed">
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
  )
}
