import { useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import {
  Activity,
  BookOpen,
  Database,
  ExternalLink,
  GitBranch,
  KeyRound,
  Layers,
  LayoutDashboard,
  MessageSquare,
  Newspaper,
  PanelLeft,
  PlayCircle,
  Scale,
  Settings,
  ShieldCheck,
} from 'lucide-react'
import { getAdminToken, setAdminToken } from '../api/client'

const NAV_GROUPS = [
  {
    title: 'Tổng quan & Giám sát',
    items: [
      { to: '/admin', label: 'Dashboard', icon: LayoutDashboard, end: true },
      { to: '/admin/jobs', label: 'Giám sát Job Crawl', icon: Activity },
      { to: '/admin/domains', label: 'Lĩnh vực & Tiến độ', icon: Layers },
    ],
  },
  {
    title: 'Thu thập & Kho dữ liệu',
    items: [
      { to: '/admin/catalog', label: 'Danh mục luật', icon: BookOpen },
      { to: '/admin/create-job', label: 'Tạo Job crawl', icon: PlayCircle },
      { to: '/admin/data', label: 'Dữ liệu & Kết quả', icon: Database },
      { to: '/admin/legal-graph', label: 'Đồ thị Pháp lý', icon: GitBranch },
    ],
  },
  {
    title: 'Hệ thống',
    items: [{ to: '/admin/settings', label: 'Cài đặt & Nguồn', icon: Settings }],
  },
]

const ROUTE_TITLES: Record<string, string> = {
  '/admin': 'Dashboard Tổng quan & Giám sát Hoạt động',
  '/admin/domains': 'Lĩnh vực & Tiến độ Phủ dữ liệu',
  '/admin/catalog': 'Quản lý Danh mục Văn bản Pháp luật',
  '/admin/legal-graph': 'Đồ thị Quan hệ Văn bản Pháp lý',
  '/admin/create-job': 'Khởi tạo Job Thu thập & Xử lý',
  '/admin/jobs': 'Giám sát Tiến độ & Nhật ký Job Crawl',
  '/admin/data': 'Kho Dữ liệu, Chất lượng & Xuất file',
  '/admin/settings': 'Cài đặt Hệ thống & Nguồn Crawl',
}

export default function AdminLayout() {
  const { pathname } = useLocation()
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const initialToken = getAdminToken()
  const [showTokenModal, setShowTokenModal] = useState(!initialToken)
  const [tokenInput, setTokenInput] = useState(initialToken)

  const saveToken = () => {
    const cleaned = tokenInput.trim()
    if (!cleaned && !import.meta.env.DEV) {
      return
    }
    setAdminToken(cleaned || 'admin123')
    setShowTokenModal(false)
    window.location.reload()
  }

  const pageTitle = ROUTE_TITLES[pathname] || 'Quản trị Hệ thống LegalVN'

  return (
    <div className="min-h-screen flex bg-slate-50/90 text-slate-900">
      {/* Modern Sticky Sidebar */}
      <aside
        className={`${
          sidebarOpen ? 'w-68' : 'w-0 overflow-hidden border-r-0'
        } w-64 bg-slate-900 text-slate-100 flex flex-col shrink-0 transition-all duration-200 h-screen sticky top-0 border-r border-slate-800`}
      >
        <div className="h-16 px-4 border-b border-slate-800/90 flex items-center gap-3 shrink-0">
          <Link to="/admin" className="flex items-center gap-3 min-w-0">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-blue-500 to-indigo-600 flex items-center justify-center shadow-md shadow-blue-600/30 shrink-0">
              <Scale className="w-4 h-4 text-white" />
            </div>
            <div className="min-w-0">
              <div className="font-extrabold text-[15px] tracking-tight text-white flex items-center gap-1.5">
                LegalVN
                <span className="px-1.5 py-0.5 text-[9px] font-bold uppercase rounded bg-blue-500/20 text-blue-300 border border-blue-400/30">
                  Admin
                </span>
              </div>
              <div className="text-[11px] text-slate-400 truncate">Trung tâm Quản trị Dữ liệu</div>
            </div>
          </Link>
        </div>

        <nav className="flex-1 overflow-y-auto p-3 space-y-5">
          {NAV_GROUPS.map((group) => (
            <div key={group.title} className="space-y-1">
              <div className="px-3 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                {group.title}
              </div>
              {group.items.map(({ to, label, icon: Icon, end }) => (
                <NavLink
                  key={to}
                  to={to}
                  end={end}
                  className={({ isActive }) =>
                    `flex items-center gap-2.5 px-3 py-2 rounded-xl text-[13px] font-medium transition-all ${
                      isActive
                        ? 'bg-gradient-to-r from-blue-600 to-indigo-600 text-white shadow-sm shadow-blue-600/25'
                        : 'text-slate-300 hover:bg-slate-800/80 hover:text-white'
                    }`
                  }
                >
                  <Icon className="w-4 h-4 shrink-0" />
                  <span className="truncate">{label}</span>
                </NavLink>
              ))}
            </div>
          ))}
        </nav>

        <div className="p-3 border-t border-slate-800 space-y-1.5 bg-slate-950/40 shrink-0">
          <Link
            to="/"
            className="flex items-center justify-between gap-2 px-3 py-2 rounded-xl text-xs font-semibold bg-emerald-500/15 text-emerald-300 border border-emerald-500/25 hover:bg-emerald-500/25 transition"
          >
            <span className="inline-flex items-center gap-2">
              <MessageSquare className="w-3.5 h-3.5" />
              Mở Client Tra cứu
            </span>
            <ExternalLink className="w-3 h-3 opacity-75" />
          </Link>
          <button
            onClick={() => setShowTokenModal(true)}
            className="w-full flex items-center gap-2 px-3 py-2 rounded-xl text-xs text-slate-400 hover:bg-slate-800 hover:text-slate-200 transition"
          >
            <KeyRound className="w-3.5 h-3.5" />
            Admin Token (Auth)
          </button>
        </div>
      </aside>

      {/* Main Content Shell with Sticky Glass Header */}
      <div className="flex-1 flex flex-col min-w-0 min-h-screen">
        <header className="h-16 bg-white/90 backdrop-blur-md border-b border-slate-200/80 px-5 flex items-center justify-between gap-3 sticky top-0 z-20 shrink-0">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setSidebarOpen((v) => !v)}
              title={sidebarOpen ? 'Thu gọn menu' : 'Mở menu'}
              className="p-2 rounded-xl text-slate-500 hover:text-slate-900 hover:bg-slate-100 transition shrink-0"
            >
              <PanelLeft className="w-4 h-4" />
            </button>
            <div className="min-w-0">
              <div className="text-sm sm:text-base font-extrabold text-slate-900 tracking-tight truncate">
                {pageTitle}
              </div>
              <div className="text-[11px] text-slate-500 hidden sm:block">
                Hệ thống Thu thập, Làm sạch & Truy vấn Văn bản Pháp luật Việt Nam
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <Link
              to="/updates"
              className="hidden md:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 bg-white text-xs font-semibold text-slate-700 hover:border-blue-300 hover:text-blue-700 transition"
            >
              <Newspaper className="w-3.5 h-3.5 text-blue-600" />
              Bản tin Client
            </Link>
            <button
              type="button"
              onClick={() => setShowTokenModal(true)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-blue-50 border border-blue-200/80 text-blue-700 text-xs font-semibold hover:bg-blue-100 transition"
            >
              <ShieldCheck className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Admin Active</span>
            </button>
          </div>
        </header>

        <main className="flex-1 overflow-auto">
          <div className="max-w-7xl mx-auto p-5 sm:p-6">
            <Outlet />
          </div>
        </main>
      </div>

      {showTokenModal && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-sm flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-2xl shadow-2xl max-w-md w-full p-6 border border-slate-200">
            <h3 className="font-bold text-lg text-slate-900">Cấu hình Admin Token</h3>
            <p className="text-xs sm:text-sm text-slate-500 mt-1">
              Token dùng để xác thực các API quản trị (mặc định trong <code>.env</code> là <code>admin123</code>).
            </p>
            <input
              type="password"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              className="mt-4 w-full border border-slate-300 rounded-xl px-3.5 py-2.5 text-sm focus:border-blue-500 focus:outline-none"
              placeholder="Nhập ADMIN_TOKEN..."
            />
            <div className="mt-5 flex justify-end gap-2">
              <button
                onClick={() => setShowTokenModal(false)}
                className="px-4 py-2 text-sm font-medium rounded-xl border border-slate-200 text-slate-700 hover:bg-slate-50"
              >
                Đóng
              </button>
              <button
                onClick={saveToken}
                className="px-4 py-2 text-sm font-semibold rounded-xl bg-blue-600 text-white hover:bg-blue-700 shadow-sm"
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
