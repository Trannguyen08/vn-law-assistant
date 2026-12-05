import { BookOpen, Calculator, Loader2, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import LegalDocumentViewerModal from '../components/LegalDocumentViewerModal'
import LegalFormModal from '../components/LegalFormModal'
import PublicLayout from '../components/PublicLayout'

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

interface BhxhPeriodDraft {
  id: number
  fromMonth: number
  fromYear: number
  toMonth: number
  toYear: number
  salary: string
}

const MONTHS = Array.from({ length: 12 }, (_, i) => i + 1)
const YEARS = Array.from({ length: 32 }, (_, i) => 1995 + i) // 1995..2026

// Helper: chỉ giữ chữ số nguyên dương (cho phép xóa rỗng hoàn toàn, không bị kẹt số 0)
const sanitizeInt = (raw: string, maxLen = 15): string => {
  const digits = raw.replace(/\D/g, '').slice(0, maxLen)
  if (!digits) return ''
  return digits.replace(/^0+(?=\d)/, '')
}

// Helper: định dạng tiền VNĐ có dấu chấm mỗi 3 số (vd: 30000000 -> 30.000.000)
const formatVnd = (digits: string): string => {
  if (!digits) return ''
  return digits.replace(/\B(?=(\d{3})+(?!\d))/g, '.')
}

// Helper: trích xuất lỗi thân thiện từ FastAPI (tránh hiển thị [object Object])
const extractApiError = (detail: unknown): string => {
  if (typeof detail === 'string' && detail.trim()) return detail
  if (Array.isArray(detail) && detail.length > 0) {
    const msgs = detail
      .map((item) => (typeof item === 'object' && item && 'msg' in item ? String((item as any).msg) : String(item)))
      .filter(Boolean)
    if (msgs.length > 0) return `Dữ liệu không hợp lệ: ${msgs.join('; ')}`
  }
  return 'Dữ liệu đầu vào không hợp lệ. Vui lòng kiểm tra lại các số đã nhập.'
}

export default function LegalCalculatorsPage() {
  const [tab, setTab] = useState<TabKey>('severance')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<CalcResult | null>(null)
  const [showFormModal, setShowFormModal] = useState(false)
  const [pdfModal, setPdfModal] = useState<{ docId: number; dieuSo: string } | null>(null)

  // State dạng chuỗi sạch để người dùng xóa được hoàn toàn số 0 & hiển thị dấu chấm tiền VNĐ
  const [sevSalary, setSevSalary] = useState('15000000')
  const [sevMonthsUnworked, setSevMonthsUnworked] = useState('2')
  const [sevContractType, setSevContractType] = useState('khong_xac_dinh')
  const [sevNoticeDays, setSevNoticeDays] = useState('45')
  const [sevReturn, setSevReturn] = useState(false)

  const [pitGross, setPitGross] = useState('30000000')
  const [pitDependents, setPitDependents] = useState('1')

  const [bhxhMode, setBhxhMode] = useState<'periods' | 'quick'>('periods')
  const [bhxhApplyInflation, setBhxhApplyInflation] = useState(true)
  const [bhxhPeriods, setBhxhPeriods] = useState<BhxhPeriodDraft[]>([
    { id: 1, fromMonth: 1, fromYear: 2019, toMonth: 12, toYear: 2021, salary: '10000000' },
    { id: 2, fromMonth: 1, fromYear: 2022, toMonth: 12, toYear: 2024, salary: '15000000' },
  ])
  const [bhxhAvg, setBhxhAvg] = useState('12000000')
  const [bhxhPre2014, setBhxhPre2014] = useState('0')
  const [bhxhFrom2014, setBhxhFrom2014] = useState('6')

  const MAX_YEAR = 2026
  const MAX_YM = MAX_YEAR * 12 + 12

  const toYm = (y: number, m: number) => y * 12 + m
  const fromYm = (ym: number) => {
    const clamped = Math.min(MAX_YM, Math.max(1995 * 12 + 1, ym))
    const year = Math.floor((clamped - 1) / 12)
    const month = ((clamped - 1) % 12) + 1
    return { year, month }
  }

  // Tự động chuẩn hóa danh sách giai đoạn:
  // 1) Trong mỗi giai đoạn: Đến >= Từ
  // 2) Giai đoạn sau luôn bắt đầu từ tháng kế tiếp trở đi so với giai đoạn trước (không trùng dù 1 tháng)
  const normalizeBhxhPeriods = (list: BhxhPeriodDraft[]): BhxhPeriodDraft[] => {
    const out: BhxhPeriodDraft[] = []
    for (let i = 0; i < list.length; i++) {
      const cur = { ...list[i] }
      if (i > 0) {
        const prev = out[i - 1]
        const minStartYm = Math.min(MAX_YM, toYm(prev.toYear, prev.toMonth) + 1)
        if (toYm(cur.fromYear, cur.fromMonth) < minStartYm) {
          const snapped = fromYm(minStartYm)
          cur.fromYear = snapped.year
          cur.fromMonth = snapped.month
        }
      }
      if (toYm(cur.toYear, cur.toMonth) < toYm(cur.fromYear, cur.fromMonth)) {
        cur.toYear = cur.fromYear
        cur.toMonth = cur.fromMonth
      }
      out.push(cur)
    }
    return out
  }

  const addBhxhPeriod = () => {
    setError('')
    const last = bhxhPeriods[bhxhPeriods.length - 1]
    if (last && toYm(last.toYear, last.toMonth) >= MAX_YM) {
      setError(`Giai đoạn cuối đã đến mốc tối đa 12/${MAX_YEAR}. Hãy giảm thời điểm kết thúc của giai đoạn trước nếu muốn thêm giai đoạn mới.`)
      return
    }
    const start = last ? fromYm(toYm(last.toYear, last.toMonth) + 1) : { year: 2025, month: 1 }
    const endYm = Math.min(MAX_YM, toYm(start.year, start.month) + 11)
    const end = fromYm(endYm)
    const nextSalary = last?.salary || '15000000'

    setBhxhPeriods((prev) =>
      normalizeBhxhPeriods([
        ...prev,
        {
          id: Date.now(),
          fromMonth: start.month,
          fromYear: start.year,
          toMonth: end.month,
          toYear: end.year,
          salary: nextSalary,
        },
      ])
    )
  }

  const updateBhxhPeriod = (id: number, patch: Partial<BhxhPeriodDraft>) => {
    setError('')
    setBhxhPeriods((prev) => {
      const updated = prev.map((p) => (p.id === id ? { ...p, ...patch } : p))
      return normalizeBhxhPeriods(updated)
    })
  }

  const removeBhxhPeriod = (id: number) => {
    setError('')
    setBhxhPeriods((prev) => (prev.length > 1 ? normalizeBhxhPeriods(prev.filter((p) => p.id !== id)) : prev))
  }

  const [inhEstate, setInhEstate] = useState('4000000000')
  const [inhSpouse, setInhSpouse] = useState(true)
  const [inhParents, setInhParents] = useState('1')
  const [inhChildren, setInhChildren] = useState('3')
  const [inhCommon, setInhCommon] = useState(true)

  const runCalc = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')

    let body: Record<string, any> = {}
    if (tab === 'severance') {
      const sal = Number(sevSalary || '0')
      if (sal <= 0) {
        setError('Vui lòng nhập Tiền lương theo HĐLĐ lớn hơn 0.')
        return
      }
      const notice = Number(sevNoticeDays || '0')
      if (notice > 120) {
        setError('Số ngày vi phạm thời hạn báo trước tối đa 120 ngày.')
        return
      }
      body = {
        monthly_salary: sal,
        months_unworked: Number(sevMonthsUnworked || '0'),
        contract_type: sevContractType,
        notice_days_violated: notice,
        return_to_work: sevReturn,
      }
    } else if (tab === 'pit') {
      const gross = Number(pitGross || '0')
      if (gross <= 0) {
        setError('Vui lòng nhập Lương Gross hàng tháng lớn hơn 0.')
        return
      }
      const deps = Number(pitDependents || '0')
      if (deps > 20) {
        setError('Số người phụ thuộc tối đa 20 người.')
        return
      }
      body = { gross_salary: gross, dependents: deps }
    } else if (tab === 'bhxh_once') {
      if (bhxhMode === 'periods') {
        if (bhxhPeriods.length === 0) {
          setError('Vui lòng thêm ít nhất 1 giai đoạn đóng BHXH.')
          return
        }
        const cleanedPeriods = []
        for (let i = 0; i < bhxhPeriods.length; i++) {
          const p = bhxhPeriods[i]
          const sal = Number(p.salary || '0')
          if (sal <= 0) {
            setError(`Giai đoạn ${i + 1}: vui lòng nhập mức lương đóng BHXH lớn hơn 0.`)
            return
          }
          if (p.fromYear > p.toYear || (p.fromYear === p.toYear && p.fromMonth > p.toMonth)) {
            setError(`Giai đoạn ${i + 1}: thời điểm bắt đầu phải nhỏ hơn hoặc bằng thời điểm kết thúc.`)
            return
          }
          cleanedPeriods.push({
            from_month: p.fromMonth,
            from_year: p.fromYear,
            to_month: p.toMonth,
            to_year: p.toYear,
            monthly_salary: sal,
          })
        }
        body = { periods: cleanedPeriods, apply_inflation: bhxhApplyInflation }
      } else {
        const avg = Number(bhxhAvg || '0')
        if (avg <= 0) {
          setError('Vui lòng nhập Mức bình quân tiền lương đóng BHXH lớn hơn 0.')
          return
        }
        const pre = Number(bhxhPre2014 || '0')
        const post = Number(bhxhFrom2014 || '0')
        if (pre + post <= 0) {
          setError('Tổng số năm đóng BHXH phải lớn hơn 0.')
          return
        }
        body = { avg_salary: avg, years_before_2014: pre, years_from_2014: post }
      }
    } else {
      const estate = Number(inhEstate || '0')
      if (estate <= 0) {
        setError('Vui lòng nhập Tổng giá trị tài sản lớn hơn 0.')
        return
      }
      const parents = Number(inhParents || '0')
      const children = Number(inhChildren || '0')
      if (parents > 4) {
        setError('Số Cha/Mẹ còn sống tối đa 4 người (cha mẹ đẻ & cha mẹ nuôi).')
        return
      }
      if (!inhSpouse && parents === 0 && children === 0) {
        setError('Cần ít nhất 1 người thuộc hàng thừa kế thứ nhất.')
        return
      }
      body = {
        total_estate: estate,
        spouse_alive: inhSpouse,
        parents_alive: parents,
        children_count: children,
        is_common_property: inhCommon,
      }
    }

    setLoading(true)
    try {
      const resp = await fetch(`/api/tools/calculate/${tab}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      })
      if (!resp.ok) {
        const ed = await resp.json().catch(() => ({}))
        throw new Error(extractApiError(ed.detail))
      }
      setResult(await resp.json())
    } catch (err: any) {
      setError(err.message || 'Lỗi tính toán')
    } finally {
      setLoading(false)
    }
  }

  return (
    <PublicLayout
      title="Bộ Công cụ Tính toán Pháp lý Chính xác (Interactive Legal Calculators)"
      subtitle="Tính toán 100% chính xác bằng công thức luật chuẩn — mỗi khoản đều gắn link mở thẳng PDF Điều luật gốc"
      onOpenFormModal={() => setShowFormModal(true)}
    >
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
                <input
                  type="text"
                  inputMode="numeric"
                  value={formatVnd(sevSalary)}
                  onChange={(e) => setSevSalary(sanitizeInt(e.target.value, 12))}
                  placeholder="15.000.000"
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Số tháng không được làm việc</label>
                <input
                  type="text"
                  inputMode="numeric"
                  value={sevMonthsUnworked}
                  onChange={(e) => setSevMonthsUnworked(sanitizeInt(e.target.value, 3))}
                  placeholder="2"
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Loại hợp đồng lao động</label>
                <select
                  value={sevContractType}
                  onChange={(e) => setSevContractType(e.target.value)}
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white"
                >
                  <option value="khong_xac_dinh">Không xác định thời hạn (báo trước 45 ngày)</option>
                  <option value="xac_dinh">Xác định thời hạn 12–36 tháng (báo trước 30 ngày)</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Số ngày vi phạm thời hạn báo trước</label>
                <input
                  type="text"
                  inputMode="numeric"
                  value={sevNoticeDays}
                  onChange={(e) => setSevNoticeDays(sanitizeInt(e.target.value, 3))}
                  placeholder="45"
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm font-mono"
                />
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
                <input
                  type="text"
                  inputMode="numeric"
                  value={formatVnd(pitGross)}
                  onChange={(e) => setPitGross(sanitizeInt(e.target.value, 12))}
                  placeholder="30.000.000"
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Số người phụ thuộc</label>
                <input
                  type="text"
                  inputMode="numeric"
                  value={pitDependents}
                  onChange={(e) => setPitDependents(sanitizeInt(e.target.value, 2))}
                  placeholder="0"
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm font-mono"
                />
              </div>
            </>
          )}

          {tab === 'bhxh_once' && (
            <>
              {/* Chuyển đổi chế độ nhập theo giai đoạn tăng lương / nhập nhanh */}
              <div className="grid grid-cols-2 gap-1.5 p-1 bg-slate-100 rounded-lg text-xs">
                <button
                  type="button"
                  onClick={() => {
                    setBhxhMode('periods')
                    setError('')
                  }}
                  className={`py-1.5 px-2 rounded-md font-semibold transition ${
                    bhxhMode === 'periods' ? 'bg-white text-blue-700 shadow-sm' : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Theo từng giai đoạn lương
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setBhxhMode('quick')
                    setError('')
                  }}
                  className={`py-1.5 px-2 rounded-md font-semibold transition ${
                    bhxhMode === 'quick' ? 'bg-white text-blue-700 shadow-sm' : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Nhập nhanh (lương BQ)
                </button>
              </div>

              {bhxhMode === 'periods' ? (
                <div className="space-y-3">
                  <div className="text-[11px] text-slate-500">
                    Nhập từng mốc lương đóng BHXH khi được tăng lương hoặc chuyển công ty. Hệ thống tự tính mức bình quân (Mbqtl) & làm tròn tháng lẻ theo Điều 70 Luật BHXH 2024.
                  </div>

                  {bhxhPeriods.map((p, idx) => {
                    const prevPeriod = idx > 0 ? bhxhPeriods[idx - 1] : null
                    const minStart = prevPeriod
                      ? fromYm(Math.min(MAX_YM, toYm(prevPeriod.toYear, prevPeriod.toMonth) + 1))
                      : { year: 1995, month: 1 }
                    const fromYears = YEARS.filter((y) => y >= minStart.year)
                    const fromMonths = MONTHS.filter((m) => p.fromYear > minStart.year || m >= minStart.month)
                    const toYears = YEARS.filter((y) => y >= p.fromYear)
                    const toMonths = MONTHS.filter((m) => p.toYear > p.fromYear || m >= p.fromMonth)

                    return (
                    <div key={p.id} className="p-3 rounded-xl border border-slate-200 bg-slate-50/70 space-y-2.5">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold text-slate-700">Giai đoạn {idx + 1}</span>
                        {bhxhPeriods.length > 1 && (
                          <button
                            type="button"
                            onClick={() => removeBhxhPeriod(p.id)}
                            className="inline-flex items-center gap-1 text-[11px] font-medium text-red-600 hover:text-red-700"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                            Xóa
                          </button>
                        )}
                      </div>

                      <div className="grid grid-cols-2 gap-2">
                        <div>
                          <label className="block text-[11px] font-medium text-slate-600 mb-1">Từ tháng / năm</label>
                          <div className="flex gap-1">
                            <select
                              value={p.fromMonth}
                              onChange={(e) => updateBhxhPeriod(p.id, { fromMonth: Number(e.target.value) })}
                              className="w-16 border border-slate-300 rounded-lg px-1.5 py-1.5 text-xs bg-white"
                            >
                              {fromMonths.map((m) => (
                                <option key={m} value={m}>T{m}</option>
                              ))}
                            </select>
                            <select
                              value={p.fromYear}
                              onChange={(e) => updateBhxhPeriod(p.id, { fromYear: Number(e.target.value) })}
                              className="flex-1 border border-slate-300 rounded-lg px-2 py-1.5 text-xs bg-white"
                            >
                              {fromYears.map((y) => (
                                <option key={y} value={y}>{y}</option>
                              ))}
                            </select>
                          </div>
                        </div>

                        <div>
                          <label className="block text-[11px] font-medium text-slate-600 mb-1">Đến tháng / năm</label>
                          <div className="flex gap-1">
                            <select
                              value={p.toMonth}
                              onChange={(e) => updateBhxhPeriod(p.id, { toMonth: Number(e.target.value) })}
                              className="w-16 border border-slate-300 rounded-lg px-1.5 py-1.5 text-xs bg-white"
                            >
                              {toMonths.map((m) => (
                                <option key={m} value={m}>T{m}</option>
                              ))}
                            </select>
                            <select
                              value={p.toYear}
                              onChange={(e) => updateBhxhPeriod(p.id, { toYear: Number(e.target.value) })}
                              className="flex-1 border border-slate-300 rounded-lg px-2 py-1.5 text-xs bg-white"
                            >
                              {toYears.map((y) => (
                                <option key={y} value={y}>{y}</option>
                              ))}
                            </select>
                          </div>
                        </div>
                      </div>

                      <div>
                        <label className="block text-[11px] font-medium text-slate-600 mb-1">Lương đóng BHXH (VNĐ/tháng)</label>
                        <input
                          type="text"
                          inputMode="numeric"
                          value={formatVnd(p.salary)}
                          onChange={(e) => updateBhxhPeriod(p.id, { salary: sanitizeInt(e.target.value, 12) })}
                          placeholder="12.000.000"
                          className="w-full border border-slate-300 rounded-lg px-3 py-1.5 text-sm font-mono bg-white"
                        />
                      </div>
                    </div>
                    )
                  })}

                  <button
                    type="button"
                    onClick={addBhxhPeriod}
                    className="w-full inline-flex items-center justify-center gap-1.5 py-2 px-3 rounded-lg border border-dashed border-blue-400 text-blue-700 hover:bg-blue-50 text-xs font-semibold transition"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    Thêm giai đoạn tăng lương
                  </button>

                  <label className="flex items-start gap-2 text-xs font-medium text-slate-700 pt-1">
                    <input
                      type="checkbox"
                      checked={bhxhApplyInflation}
                      onChange={(e) => setBhxhApplyInflation(e.target.checked)}
                      className="mt-0.5"
                    />
                    <span>Áp dụng hệ số trượt giá tiền lương BHXH (TT 01/2025/TT-BLĐTBXH)</span>
                  </label>
                </div>
              ) : (
                <>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Mức bình quân tiền lương đóng BHXH (VNĐ/tháng)</label>
                    <input
                      type="text"
                      inputMode="numeric"
                      value={formatVnd(bhxhAvg)}
                      onChange={(e) => setBhxhAvg(sanitizeInt(e.target.value, 12))}
                      placeholder="12.000.000"
                      className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Số năm đóng TRƯỚC năm 2014 (hệ số 1,5)</label>
                    <input
                      type="text"
                      inputMode="numeric"
                      value={bhxhPre2014}
                      onChange={(e) => setBhxhPre2014(sanitizeInt(e.target.value, 2))}
                      placeholder="0"
                      className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Số năm đóng TỪ năm 2014 trở đi (hệ số 2,0)</label>
                    <input
                      type="text"
                      inputMode="numeric"
                      value={bhxhFrom2014}
                      onChange={(e) => setBhxhFrom2014(sanitizeInt(e.target.value, 2))}
                      placeholder="6"
                      className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm font-mono"
                    />
                  </div>
                </>
              )}
            </>
          )}

          {tab === 'inheritance' && (
            <>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Tổng giá trị tài sản (VNĐ)</label>
                <input
                  type="text"
                  inputMode="numeric"
                  value={formatVnd(inhEstate)}
                  onChange={(e) => setInhEstate(sanitizeInt(e.target.value, 15))}
                  placeholder="4.000.000.000"
                  className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm font-mono"
                />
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
                  <input
                    type="text"
                    inputMode="numeric"
                    value={inhParents}
                    onChange={(e) => setInhParents(sanitizeInt(e.target.value, 1))}
                    placeholder="0"
                    className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm font-mono"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Số người Con</label>
                  <input
                    type="text"
                    inputMode="numeric"
                    value={inhChildren}
                    onChange={(e) => setInhChildren(sanitizeInt(e.target.value, 2))}
                    placeholder="0"
                    className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm font-mono"
                  />
                </div>
              </div>
            </>
          )}

          {error && (
            <div className="p-2.5 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 font-medium">
              {error}
            </div>
          )}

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

      <LegalFormModal open={showFormModal} onClose={() => setShowFormModal(false)} />
      {pdfModal && (
        <LegalDocumentViewerModal
          documentId={pdfModal.docId}
          articles={[pdfModal.dieuSo]}
          initialArticle={pdfModal.dieuSo}
          onClose={() => setPdfModal(null)}
        />
      )}
    </PublicLayout>
  )
}
