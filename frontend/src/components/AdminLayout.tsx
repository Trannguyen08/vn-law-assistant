import { useState } from 'react'
import { Link, NavLink, Outlet } from 'react-router-dom'
import {
  Activity,
  BookOpen,
  Database,
  GitBranch,
  KeyRound,
  Layers,
  LayoutDashboard,
  MessageSquare,
  PlayCircle,
  Scale,
  Settings,
} from 'lucide-react'
import { getAdminToken, setAdminToken } from '../api/client'

const NAV_ITEMS = [
  { to: '/admin', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/admin/domains', label: 'Lĩnh vực & Tiến độ', icon: Layers },
  { to: '/admin/catalog', label: 'Danh mục luật', icon: BookOpen },
  { to: '/admin/legal-graph', label: 'Đồ thị Pháp lý', icon: GitBranch },
  { to: '/admin/create-job', label: 'Tạo Job crawl', icon: PlayCircle },
  { to: '/admin/jobs', label: 'Giám sát Job', icon: Activity },
  { to: '/admin/data', label: 'Dữ liệu & Kết quả', icon: Database },
  { to: '/admin/settings', label: 'Cài đặt', icon: Settings },
]

export default function AdminLayout() {
  const [showTokenModal, setShowTokenModal] = useState(false)
  const [tokenInput, setTokenInput] = useState(getAdminToken())

  const saveToken = () => {
    setAdminToken(tokenInput.trim() || 'admin123')
    setShowTokenModal(false)
    window.location.reload()
  }

  return (
    <div className="min-h-screen flex bg-slate-50">
      {/* Sidebar */}
      <aside className="w-64 bg-slate-900 text-slate-100 flex flex-col shrink-0">
        <div className="p-5 border-b border-slate-800 flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-blue-600 flex items-center justify-center">
            <Scale className="w-5 h-5 text-white" />
          </div>
          <div>
            <div className="font-bold text-base tracking-tight">LegalVN Admin</div>
            <div className="text-xs text-slate-400">Quản trị dữ liệu luật</div>
          </div>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition ${
                  isActive
                    ? 'bg-blue-600 text-white'
                    : 'text-slate-300 hover:bg-slate-800 hover:text-white'
                }`
              }
            >
              <Icon className="w-4 h-4" />
              {label}
            </NavLink>
          ))}
        </nav>

        <div className="p-3 border-t border-slate-800 space-y-2">
          <Link
            to="/"
            className="flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm bg-emerald-600/20 text-emerald-300 hover:bg-emerald-600/30 transition"
          >
            <MessageSquare className="w-4 h-4" />
            Mở Chat Box tra cứu
          </Link>
          <button
            onClick={() => setShowTokenModal(true)}
            className="w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs text-slate-400 hover:bg-slate-800 hover:text-slate-200 transition"
          >
            <KeyRound className="w-3.5 h-3.5" />
            Admin Token (Auth)
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 overflow-auto">
        <div className="max-w-7xl mx-auto p-6">
          <Outlet />
        </div>
      </main>

      {showTokenModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl shadow-xl max-w-md w-full p-6">
            <h3 className="font-semibold text-lg text-slate-800">Cấu hình Admin Token</h3>
            <p className="text-sm text-slate-500 mt-1">
              Token dùng để xác thực các API quản trị (mặc định trong <code>.env</code> là <code>admin123</code>).
            </p>
            <input
              type="password"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              className="mt-4 w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
              placeholder="Nhập ADMIN_TOKEN..."
            />
            <div className="mt-4 flex justify-end gap-2">
              <button
                onClick={() => setShowTokenModal(false)}
                className="px-4 py-2 text-sm rounded-lg border border-slate-300 text-slate-700 hover:bg-slate-50"
              >
                Đóng
              </button>
              <button
                onClick={saveToken}
                className="px-4 py-2 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700"
              >
                Lưu & Tải lại
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
