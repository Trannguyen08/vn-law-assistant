import { Navigate, Route, Routes } from 'react-router-dom'
import AdminLayout from './components/AdminLayout'
import CatalogPage from './pages/CatalogPage'
import ChatPage from './pages/ChatPage'
import ContractScannerPage from './pages/ContractScannerPage'
import CreateJobPage from './pages/CreateJobPage'
import DashboardPage from './pages/DashboardPage'
import DataPage from './pages/DataPage'
import DomainsProgressPage from './pages/DomainsProgressPage'
import JobsPage from './pages/JobsPage'
import LegalCalculatorsPage from './pages/LegalCalculatorsPage'
import LegalDiffPage from './pages/LegalDiffPage'
import LegalGraphPage from './pages/LegalGraphPage'
import SettingsPage from './pages/SettingsPage'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<ChatPage />} />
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
  )
}
