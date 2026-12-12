import {
  Calculator,
  FileDiff,
  FileSignature,
  MessageSquare,
  Newspaper,
  Scale,
  Settings,
  ShieldAlert,
} from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'

interface PublicTopBarProps {
  onOpenFormModal?: () => void
}

const NAV_ITEMS = [
  { to: '/', label: 'Hỏi đáp AI', icon: MessageSquare },
  { to: '/updates', label: 'Bản tin mới', icon: Newspaper, badge: 'Mới' },
  { to: '/tools/diff', label: 'So sánh Luật', icon: FileDiff },
  { to: '/tools/contract-scan', label: 'Quét Hợp đồng', icon: ShieldAlert },
  { to: '/tools/calculators', label: 'Tính toán', icon: Calculator },
]

export default function PublicTopBar({ onOpenFormModal }: PublicTopBarProps) {
  const { pathname } = useLocation()

  return (
    <header className="h-14 bg-white/95 backdrop-blur-md border-b border-slate-200/90 px-4 sm:px-5 flex items-center justify-between gap-3 sticky top-0 z-30 shrink-0">
      {/* Left: Brand Logo cố định 100% vị trí trên mọi trang (không bị dịch chuyển) */}
      <div className="flex items-center gap-2.5 shrink-0">
        <Link to="/" className="flex items-center gap-2 group">
          <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-blue-600 to-indigo-600 flex items-center justify-center shadow-sm shadow-blue-600/20 group-hover:scale-105 transition shrink-0">
            <Scale className="w-4 h-4 text-white" />
          </div>
          <span className="font-extrabold text-[15px] tracking-tight text-slate-900 hidden sm:inline">
            LegalVN
          </span>
        </Link>
      </div>

      {/* Center: Unified Navigation Bar — đồng nhất 100% giữa Chat và các Tiện ích */}
      <nav className="flex items-center gap-1 overflow-x-auto no-scrollbar py-1">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon
          const active = item.to === '/' ? pathname === '/' : pathname.startsWith(item.to)
          return (
            <Link
              key={item.to}
              to={item.to}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs sm:text-[13px] font-semibold whitespace-nowrap transition-all ${
                active
                  ? 'bg-blue-600 text-white shadow-sm shadow-blue-600/20'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-slate-100'
              }`}
            >
              <Icon className={`w-3.5 h-3.5 shrink-0 ${active ? 'text-white' : 'text-slate-500'}`} />
              <span>{item.label}</span>
              {item.badge && !active && (
                <span className="px-1.5 py-0.5 rounded-full bg-blue-50 text-blue-700 text-[9px] font-bold uppercase leading-none">
                  {item.badge}
                </span>
              )}
            </Link>
          )
        })}
      </nav>

      {/* Right: Tạo Đơn .DOCX + Quản trị */}
      <div className="flex items-center gap-2 shrink-0">
        {onOpenFormModal && (
          <button
            type="button"
            onClick={onOpenFormModal}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold shadow-sm shadow-emerald-600/20 transition whitespace-nowrap"
          >
            <FileSignature className="w-3.5 h-3.5" />
            <span className="hidden md:inline">Tạo Đơn .DOCX</span>
          </button>
        )}
        <Link
          to="/admin"
          title="Trang Quản trị"
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 bg-slate-50 hover:bg-slate-900 hover:text-white hover:border-slate-900 text-slate-700 text-xs font-semibold transition whitespace-nowrap"
        >
          <Settings className="w-3.5 h-3.5" />
          <span className="hidden lg:inline">Quản trị</span>
        </Link>
      </div>
    </header>
  )
}
