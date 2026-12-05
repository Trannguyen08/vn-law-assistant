import { ReactNode } from 'react'
import PublicTopBar from './PublicTopBar'

interface PublicLayoutProps {
  title: string
  subtitle?: string
  onOpenFormModal?: () => void
  children: ReactNode
}

export default function PublicLayout({ title, subtitle, onOpenFormModal, children }: PublicLayoutProps) {
  return (
    <div className="min-h-screen bg-slate-50/90 flex flex-col text-slate-900">
      <PublicTopBar onOpenFormModal={onOpenFormModal} />

      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 py-5 space-y-5">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h1 className="text-lg sm:text-xl font-extrabold text-slate-900 tracking-tight">{title}</h1>
            {subtitle && <p className="text-xs sm:text-sm text-slate-500 mt-0.5">{subtitle}</p>}
          </div>
        </div>
        {children}
      </main>
    </div>
  )
}
