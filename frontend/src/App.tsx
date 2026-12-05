import { Suspense, lazy } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import ChatPage from './pages/ChatPage'

// Tách bundle theo route (Code-splitting) để trang Hỏi đáp Client tải tức thì
const LegalUpdatesPage = lazy(() => import('./pages/LegalUpdatesPage'))
const LegalUpdateDetailPage = lazy(() => import('./pages/LegalUpdateDetailPage'))
const LegalDiffPage = lazy(() => import('./pages/LegalDiffPage'))
const ContractScannerPage = lazy(() => import('./pages/ContractScannerPage'))
const LegalCalculatorsPage = lazy(() => import('./pages/LegalCalculatorsPage'))

const AdminLayout = lazy(() => import('./components/AdminLayout'))
const DashboardPage = lazy(() => import('./pages/DashboardPage'))
const DomainsProgressPage = lazy(() => import('./pages/DomainsProgressPage'))
const CatalogPage = lazy(() => import('./pages/CatalogPage'))
const LegalGraphPage = lazy(() => import('./pages/LegalGraphPage'))
const CreateJobPage = lazy(() => import('./pages/CreateJobPage'))
const JobsPage = lazy(() => import('./pages/JobsPage'))
const DataPage = lazy(() => import('./pages/DataPage'))
const SettingsPage = lazy(() => import('./pages/SettingsPage'))

function PageFallback() {
  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center">
      <div className="flex items-center gap-2.5 text-sm font-medium text-slate-500">
        <span className="w-4 h-4 rounded-full border-2 border-blue-600 border-t-transparent animate-spin" />
        Đang tải trang...
      </div>
    </div>
  )
}

export default function App() {
  return (
    <Suspense fallback={<PageFallback />}>
      <Routes>
        <Route path="/" element={<ChatPage />} />
        <Route path="/updates" element={<LegalUpdatesPage />} />
        <Route path="/updates/:docId" element={<LegalUpdateDetailPage />} />
        <Route path="/tools/diff" element={<LegalDiffPage />} />
        <Route path="/tools/contract-scan" element={<ContractScannerPage />} />
        <Route path="/tools/calculators" element={<LegalCalculatorsPage />} />
        <Route path="/admin" element={<AdminLayout />}>
          <Route index element={<DashboardPage />} />
          <Route path="domains" element={<DomainsProgressPage />} />
          <Route path="catalog" element={<CatalogPage />} />
          <Route path="legal-graph" element={<LegalGraphPage />} />
          <Route path="create-job" element={<CreateJobPage />} />
          <Route path="jobs" element={<JobsPage />} />
          <Route path="data" element={<DataPage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  )
}
