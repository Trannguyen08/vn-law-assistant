import { Calculator, FileDiff, FileSignature, MessageSquare, Scale, ShieldAlert } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'

interface PublicNavBarProps {
  onOpenFormModal?: () => void
}

const NAV_ITEMS = [
  { to: '/', label: 'Hỏi đáp AI', icon: MessageSquare },
  { to: '/tools/diff', label: 'So sánh Luật', icon: FileDiff },
  { to: '/tools/contract-scan', label: 'Quét Hợp đồng', icon: ShieldAlert },
  { to: '/tools/calculators', label: 'Tính toán Pháp lý', icon: Calculator },
]

export default function PublicNavBar({ onOpenFormModal }: PublicNavBarProps) {
  const { pathname } = useLocation()

  return (
    <header className="bg-slate-900 text-white border-b border-slate-800 sticky top-0 z-30">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-3">
        <Link to="/" className="flex items-center gap-2.5 shrink-0">
          <div className="w-8 h-8 rounded-lg bg-blue-600 flex items-center justify-center">
            <Scale className="w-4 h-4 text-white" />
          </div>
          <span className="font-bold text-sm sm:text-base tracking-tight">LegalVN</span>
        </Link>

        <nav className="flex items-center gap-1 overflow-x-auto">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon
            const active = pathname === item.to
            return (
              <Link
                key={item.to}
                to={item.to}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs sm:text-sm font-medium whitespace-nowrap transition ${
                  active
                    ? 'bg-blue-600 text-white shadow-sm'
                    : 'text-slate-300 hover:text-white hover:bg-slate-800'
                }`}
              >
                <Icon className="w-4 h-4" />
                {item.label}
              </Link>
            )
          })}
        </nav>

        <div className="flex items-center gap-2 shrink-0">
          {onOpenFormModal && (
            <button
              type="button"
              onClick={onOpenFormModal}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs sm:text-sm font-semibold transition"
            >
              <FileSignature className="w-4 h-4" />
              <span className="hidden sm:inline">Tạo Đơn .DOCX</span>
            </button>
          )}
          <Link
            to="/admin"
            className="text-xs px-2.5 py-1.5 rounded-lg border border-slate-700 text-slate-300 hover:text-white hover:bg-slate-800 transition"
          >
            Quản trị
          </Link>
        </div>
      </div>
    </header>
  )
}
