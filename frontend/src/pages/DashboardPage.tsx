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
  BookOpen,
  CheckCircle2,
  Database,
  FileText,
  PlayCircle,
  RefreshCw,
  Sparkles,
  Tag,
} from 'lucide-react'
import { apiFetch } from '../api/client'

const COLORS = ['#2563eb', '#10b981', '#f59e0b', '#8b5cf6', '#ec4899', '#06b6d4', '#f97316', '#64748b']

export default function DashboardPage() {
  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [seeding, setSeeding] = useState(false)
  const [error, setError] = useState('')
  const navigate = useNavigate()

  const load = async (checkSources = false) => {
    setLoading(true)
    setError('')
    try {
      const res = await apiFetch(`/api/dashboard/summary?check_sources=${checkSources}`)
      setData(res)
    } catch (e: any) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load(false)
  }, [])

  const runDemoSeed = async () => {
    setSeeding(true)
    try {
      const job = await apiFetch('/api/jobs', {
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
    return <div className="p-8 text-center text-slate-500">Đang tải thống kê Dashboard...</div>
  }

  if (error) {
    return (
      <div className="p-6 bg-red-50 border border-red-200 rounded-xl text-red-700">
        Không thể tải Dashboard: {error}. Vui lòng kiểm tra Admin Token ở góc trái dưới.
      </div>
    )
  }

  const totals = data?.totals || {}
  const charts = data?.charts || {}

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Dashboard Tổng quan</h1>
          <p className="text-sm text-slate-500">
            Theo dõi kho văn bản pháp luật Việt Nam, tiến độ crawl, nhãn và chỉ mục RAG
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={runDemoSeed}
            disabled={seeding}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-emerald-600 text-white text-sm font-medium hover:bg-emerald-700 disabled:opacity-50"
          >
            <Sparkles className="w-4 h-4" />
            {seeding ? 'Đang nạp...' : 'Nạp 7 bộ luật mẫu offline'}
          </button>
          <Link
            to="/admin/create-job"
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 text-white text-sm font-medium hover:bg-blue-700"
          >
            <PlayCircle className="w-4 h-4" />
            Tạo Job Crawl
          </Link>
          <button
            onClick={() => load(true)}
            className="inline-flex items-center gap-2 px-3 py-2 rounded-lg border border-slate-300 bg-white text-slate-700 text-sm hover:bg-slate-50"
          >
            <RefreshCw className="w-4 h-4" />
            Kiểm tra nguồn
          </button>
        </div>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
        {[
          { label: 'Văn bản đã crawl', value: totals.documents ?? 0, sub: `/ ${totals.catalog ?? 0} danh mục`, icon: FileText, color: 'text-blue-600 bg-blue-50' },
          { label: 'Tổng số Điều luật', value: totals.articles ?? 0, sub: 'Cấu trúc cây', icon: BookOpen, color: 'text-indigo-600 bg-indigo-50' },
          { label: 'Tổng số Nhãn', value: totals.labels ?? 0, sub: 'Rule / LLM / Manual', icon: Tag, color: 'text-purple-600 bg-purple-50' },
          { label: 'Điểm chất lượng TB', value: `${totals.avg_quality ?? 0}/100`, sub: 'Báo cáo chất lượng', icon: CheckCircle2, color: 'text-emerald-600 bg-emerald-50' },
          { label: 'Chunks RAG', value: totals.chunks ?? 0, sub: `${totals.exports ?? 0} file xuất`, icon: Database, color: 'text-amber-600 bg-amber-50' },
        ].map((card, i) => {
          const Icon = card.icon
          return (
            <div key={i} className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-500">{card.label}</span>
                <span className={`p-2 rounded-lg ${card.color}`}>
                  <Icon className="w-4 h-4" />
                </span>
              </div>
              <div className="mt-2 text-2xl font-bold text-slate-900">{card.value}</div>
              <div className="text-xs text-slate-400 mt-0.5">{card.sub}</div>
            </div>
          )
        })}
      </div>

      {/* Charts */}
      <div className="grid lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <h2 className="font-semibold text-slate-800 mb-4">Văn bản theo Lĩnh vực</h2>
          {(charts.by_domain || []).length === 0 ? (
            <div className="h-60 flex items-center justify-center text-sm text-slate-400">
              Chưa có dữ liệu. Hãy crawl hoặc bấm "Nạp 7 bộ luật mẫu offline".
            </div>
          ) : (
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={charts.by_domain} layout="vertical" margin={{ left: 20, right: 20 }}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis type="number" allowDecimals={false} />
                  <YAxis type="category" dataKey="name" width={130} tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Bar dataKey="value" fill="#2563eb" radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <h2 className="font-semibold text-slate-800 mb-4">Phân bố theo Loại văn bản & Năm</h2>
          {(charts.by_type || []).length === 0 ? (
            <div className="h-60 flex items-center justify-center text-sm text-slate-400">
              Chưa có dữ liệu biểu đồ.
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-2 h-64">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={charts.by_type} dataKey="value" nameKey="name" outerRadius={75} label>
                    {(charts.by_type || []).map((_: any, idx: number) => (
                      <Cell key={idx} fill={COLORS[idx % COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip />
                </PieChart>
              </ResponsiveContainer>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={charts.by_year}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} />
                  <Tooltip />
                  <Bar dataKey="value" fill="#10b981" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
      </div>

      {/* Sources + Recent Jobs */}
      <div className="grid lg:grid-cols-3 gap-6">
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <h2 className="font-semibold text-slate-800 mb-3">Trạng thái Nguồn dữ liệu</h2>
          <div className="space-y-3">
            {(data?.sources || []).map((src: any) => (
              <div key={src.name} className="p-3 rounded-lg bg-slate-50 border border-slate-200 flex items-center justify-between">
                <div>
                  <div className="font-medium text-sm text-slate-800">{src.display_name}</div>
                  <div className="text-xs text-slate-500">{src.base_url}</div>
                </div>
                <span
                  className={`px-2.5 py-1 rounded-full text-xs font-medium ${
                    src.online ? 'bg-emerald-100 text-emerald-700' : 'bg-red-100 text-red-700'
                  }`}
                >
                  {src.online ? 'Sẵn sàng' : 'Không kết nối'}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <div className="flex items-center justify-between mb-3">
            <h2 className="font-semibold text-slate-800">Job gần nhất</h2>
            <Link to="/admin/jobs" className="text-xs text-blue-600 hover:underline">
              Xem tất cả →
            </Link>
          </div>
          {(data?.recent_jobs || []).length === 0 ? (
            <div className="text-sm text-slate-400 py-8 text-center">Chưa có Job nào được chạy.</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-slate-500 border-b border-slate-200">
                    <th className="py-2">Job</th>
                    <th className="py-2">Trạng thái</th>
                    <th className="py-2">Tiến độ</th>
                    <th className="py-2">OK / Lỗi</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {data.recent_jobs.map((j: any) => (
                    <tr key={j.id} className="hover:bg-slate-50">
                      <td className="py-2.5 font-medium text-slate-800">
                        <Link to={`/admin/jobs?jobId=${j.id}`} className="hover:text-blue-600">
                          #{j.id} {j.ten_job}
                        </Link>
                      </td>
                      <td className="py-2.5">
                        <span className="px-2 py-0.5 rounded-full text-xs bg-slate-100 text-slate-700">
                          {j.trang_thai}
                        </span>
                      </td>
                      <td className="py-2.5">{j.tien_do}%</td>
                      <td className="py-2.5">
                        <span className="text-emerald-600 font-medium">{j.so_van_ban_ok}</span> /{' '}
                        <span className="text-red-500">{j.so_van_ban_loi}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
