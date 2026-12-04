import { BookOpen, Calculator, Loader2 } from 'lucide-react'
import { useState } from 'react'
import LegalDocumentViewerModal from '../components/LegalDocumentViewerModal'
import LegalFormModal from '../components/LegalFormModal'
import PublicNavBar from '../components/PublicNavBar'

interface CalcCitation {
  label: string
  so_hieu: string
  dieu_so: string
  document_id?: number | null
}

interface CalcBreakdownItem {
  label: string
  amount: number
  display: string
  formula: string
  citation?: CalcCitation
}

interface CalcResult {
  calculator: string
  title: string
  total_amount: number
  total_display: string
  pit_display?: string
  note: string
  breakdown: CalcBreakdownItem[]
}

type TabKey = 'severance' | 'pit' | 'bhxh_once' | 'inheritance'

export default function LegalCalculatorsPage() {
  const [tab, setTab] = useState<TabKey>('severance')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<CalcResult | null>(null)
  const [showFormModal, setShowFormModal] = useState(false)
  const [pdfModal, setPdfModal] = useState<{ docId: number; dieuSo: string } | null>(null)

  // State cho 4 máy tính
  const [sevSalary, setSevSalary] = useState(15000000)
  const [sevMonthsUnworked, setSevMonthsUnworked] = useState(2)
  const [sevContractType, setSevContractType] = useState('khong_xac_dinh')
  const [sevNoticeDays, setSevNoticeDays] = useState(45)
  const [sevReturn, setSevReturn] = useState(false)

  const [pitGross, setPitGross] = useState(30000000)
  const [pitDependents, setPitDependents] = useState(1)

  const [bhxhAvg, setBhxhAvg] = useState(12000000)
  const [bhxhPre2014, setBhxhPre2014] = useState(0)
  const [bhxhFrom2014, setBhxhFrom2014] = useState(6)

  const [inhEstate, setInhEstate] = useState(4000000000)
  const [inhSpouse, setInhSpouse] = useState(true)
  const [inhParents, setInhParents] = useState(1)
  const [inhChildren, setInhChildren] = useState(3)
  const [inhCommon, setInhCommon] = useState(true)

  const runCalc = async (e: React.FormEvent) => {
    e.preventDefault()
    setLoading(true)
    setError('')
    try {
      let body: Record<string, any> = {}
      if (tab === 'severance') {
        body = {
          monthly_salary: Number(sevSalary),
          months_unworked: Number(sevMonthsUnworked),
          contract_type: sevContractType,
          notice_days_violated: Number(sevNoticeDays),
          return_to_work: sevReturn,
        }
      } else if (tab === 'pit') {
        body = { gross_salary: Number(pitGross), dependents: Number(pitDependents) }
      } else if (tab === 'bhxh_once') {
        body = {
          avg_salary: Number(bhxhAvg),
          years_before_2014: Number(bhxhPre2014),
          years_from_2014: Number(bhxhFrom2014),
        }
      } else {
        body = {
          total_estate: Number(inhEstate),
          spouse_alive: inhSpouse,
          parents_alive: Number(inhParents),
          children_count: Number(inhChildren),
          is_common_property: inhCommon,
        }
      }
      const resp = await fetch(`/api/tools/calculate/${tab}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      })
      if (!resp.ok) {
        const ed = await resp.json().catch(() => ({}))
        throw new Error(ed.detail || 'Dữ liệu đầu vào không hợp lệ')
      }
      setResult(await resp.json())
    } catch (err: any) {
      setError(err.message || 'Lỗi tính toán')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col">
      <PublicNavBar onOpenFormModal={() => setShowFormModal(true)} />

      <main className="max-w-6xl w-full mx-auto px-4 sm:px-6 py-6 space-y-5">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
            <Calculator className="w-6 h-6 text-blue-600" />
            Bộ Công cụ Tính toán Pháp lý Chính xác (Interactive Legal Calculators)
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            Tính toán 100% chính xác bằng công thức luật chuẩn (không sai số nhẩm như LLM) — mỗi khoản đều gắn link mở thẳng PDF Điều luật gốc.
          </p>
        </div>

        {/* 4 Tabs */}
        <div className="flex flex-wrap gap-2">
          {(
            [
              ['severance', '1. Bồi thường đuổi việc trái luật'],
              ['pit', '2. Thuế TNCN & Lương Gross → Net'],
              ['bhxh_once', '3. Bảo hiểm xã hội 1 lần'],
              ['inheritance', '4. Chia thừa kế theo pháp luật'],
            ] as [TabKey, string][]
          ).map(([k, label]) => (
            <button
              key={k}
              type="button"
              onClick={() => {
                setTab(k)
                setResult(null)
                setError('')
              }}
              className={`px-4 py-2 rounded-xl text-xs sm:text-sm font-semibold border transition ${
                tab === k
                  ? 'bg-blue-600 text-white border-blue-600 shadow-sm'
                  : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Form nhập thông số */}
          <form onSubmit={runCalc} className="lg:col-span-5 bg-white rounded-xl border border-slate-200 p-5 space-y-4 shadow-sm h-fit">
            {tab === 'severance' && (
              <>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Tiền lương theo HĐLĐ (VNĐ/tháng)</label>
                  <input type="number" value={sevSalary} onChange={(e) => setSevSalary(Number(e.target.value))} className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm" />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Số tháng không được làm việc</label>
                  <input type="number" step="0.5" value={sevMonthsUnworked} onChange={(e) => setSevMonthsUnworked(Number(e.target.value))} className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm" />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Loại hợp đồng lao động</label>
                  <select value={sevContractType} onChange={(e) => setSevContractType(e.target.value)} className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white">
                    <option value="khong_xac_dinh">Không xác định thời hạn (báo trước 45 ngày)</option>
                    <option value="xac_dinh">Xác định thời hạn 12–36 tháng (báo trước 30 ngày)</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Số ngày vi phạm thời hạn báo trước</label>
                  <input type="number" value={sevNoticeDays} onChange={(e) => setSevNoticeDays(Number(e.target.value))} className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm" />
                </div>
                <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
                  <input type="checkbox" checked={sevReturn} onChange={(e) => setSevReturn(e.target.checked)} />
                  Người lao động muốn quay trở lại làm việc
                </label>
              </>
            )}

            {tab === 'pit' && (
              <>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Lương Gross hàng tháng (VNĐ)</label>
                  <input type="number" value={pitGross} onChange={(e) => setPitGross(Number(e.target.value))} className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm" />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Số người phụ thuộc</label>
                  <input type="number" value={pitDependents} onChange={(e) => setPitDependents(Number(e.target.value))} className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm" />
                </div>
              </>
            )}

            {tab === 'bhxh_once' && (
              <>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Mức bình quân tiền lương đóng BHXH (VNĐ/tháng)</label>
                  <input type="number" value={bhxhAvg} onChange={(e) => setBhxhAvg(Number(e.target.value))} className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm" />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Số năm đóng TRƯỚC năm 2014 (hệ số 1,5)</label>
                  <input type="number" step="0.5" value={bhxhPre2014} onChange={(e) => setBhxhPre2014(Number(e.target.value))} className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm" />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Số năm đóng TỪ năm 2014 trở đi (hệ số 2,0)</label>
                  <input type="number" step="0.5" value={bhxhFrom2014} onChange={(e) => setBhxhFrom2014(Number(e.target.value))} className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm" />
                </div>
              </>
            )}

            {tab === 'inheritance' && (
              <>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Tổng giá trị tài sản (VNĐ)</label>
                  <input type="number" value={inhEstate} onChange={(e) => setInhEstate(Number(e.target.value))} className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm" />
                </div>
                <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
                  <input type="checkbox" checked={inhCommon} onChange={(e) => setInhCommon(e.target.checked)} />
                  Là tài sản chung của hai vợ chồng (chia đôi 50% trước)
                </label>
                <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
                  <input type="checkbox" checked={inhSpouse} onChange={(e) => setInhSpouse(e.target.checked)} />
                  Vợ / Chồng còn sống
                </label>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Số Cha/Mẹ còn sống</label>
                    <input type="number" min={0} max={4} value={inhParents} onChange={(e) => setInhParents(Number(e.target.value))} className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm" />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Số người Con</label>
                    <input type="number" min={0} max={20} value={inhChildren} onChange={(e) => setInhChildren(Number(e.target.value))} className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm" />
                  </div>
                </div>
              </>
            )}

            {error && <div className="text-xs text-red-600 font-medium">{error}</div>}

            <button
              type="submit"
              disabled={loading}
              className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-sm font-bold disabled:opacity-50"
            >
              {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Calculator className="w-4 h-4" />}
              Tính toán ngay
            </button>
          </form>

          {/* Kết quả chi tiết */}
          <div className="lg:col-span-7 space-y-4">
            {!result ? (
              <div className="bg-white rounded-xl border border-dashed border-slate-300 p-10 text-center text-sm text-slate-500">
                Nhập thông số bên trái và bấm <strong>Tính toán ngay</strong> để xem bảng phân tích chi tiết kèm căn cứ PDF gốc.
              </div>
            ) : (
              <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
                <div className="p-4 rounded-xl bg-gradient-to-r from-blue-600 to-indigo-600 text-white">
                  <div className="text-xs uppercase tracking-wider opacity-85">{result.title}</div>
                  <div className="text-2xl sm:text-3xl font-extrabold mt-1">{result.total_display}</div>
                  {result.pit_display && (
                    <div className="text-xs mt-1 text-blue-100">Thuế TNCN phải nộp: {result.pit_display}</div>
                  )}
                </div>

                <div className="divide-y divide-slate-200 border border-slate-200 rounded-xl overflow-hidden">
                  {result.breakdown.map((row, idx) => (
                    <div key={idx} className="p-3.5 flex flex-wrap items-center justify-between gap-2 bg-white hover:bg-slate-50">
                      <div className="min-w-0 flex-1">
                        <div className="text-sm font-semibold text-slate-900">{row.label}</div>
                        <div className="text-xs text-slate-500 mt-0.5">{row.formula}</div>
                        {row.citation?.document_id && (
                          <button
                            type="button"
                            onClick={() =>
                              setPdfModal({ docId: row.citation!.document_id!, dieuSo: row.citation!.dieu_so })
                            }
                            className="mt-1.5 inline-flex items-center gap-1 text-[11px] font-semibold text-blue-700 hover:underline"
                          >
                            <BookOpen className="w-3 h-3" />
                            {row.citation.label}
                          </button>
                        )}
                      </div>
                      <div className="text-sm font-bold text-slate-900 whitespace-nowrap">{row.display}</div>
                    </div>
                  ))}
                </div>

                <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-950">
                  <strong>Lưu ý pháp lý:</strong> {result.note}
                </div>
              </div>
            )}
          </div>
        </div>
      </main>

      <LegalFormModal open={showFormModal} onClose={() => setShowFormModal(false)} />
      {pdfModal && (
        <LegalDocumentViewerModal
          documentId={pdfModal.docId}
          articles={[pdfModal.dieuSo]}
          initialArticle={pdfModal.dieuSo}
          onClose={() => setPdfModal(null)}
        />
      )}
    </div>
  )
}
