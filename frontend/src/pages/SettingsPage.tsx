import { useEffect, useState } from 'react'
import { CheckCircle2, Save } from 'lucide-react'
import { apiFetch } from '../api/client'

export default function SettingsPage() {
  const [cfg, setCfg] = useState<any>(null)
  const [apiKey, setApiKey] = useState('')
  const [saved, setSaved] = useState(false)

  const load = async () => {
    const data = await apiFetch('/api/settings')
    setCfg(data)
  }

  useEffect(() => {
    load()
  }, [])

  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!cfg) return
    const payload: any = {
      claude_model: cfg.claude_model,
      enable_llm_labeling: cfg.enable_llm_labeling,
      crawl_rate_limit_rps: Number(cfg.crawl_rate_limit_rps),
      enable_dense_embedding: cfg.enable_dense_embedding,
      embedding_model: cfg.embedding_model,
    }
    if (apiKey.trim()) {
      payload.anthropic_api_key = apiKey.trim()
    }
    const updated = await apiFetch('/api/settings', {
      method: 'PUT',
      body: JSON.stringify(payload),
    })
    setCfg(updated)
    setApiKey('')
    setSaved(true)
    setTimeout(() => setSaved(false), 2500)
  }

  if (!cfg) return <div className="p-8 text-slate-500">Đang tải cài đặt...</div>

  return (
    <div className="max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Cài đặt Hệ thống</h1>
        <p className="text-sm text-slate-500">
          Cấu hình Claude API key, tốc độ crawl (rate limit), model embedding và nguồn dữ liệu.
        </p>
      </div>

      <form onSubmit={save} className="bg-white rounded-xl border border-slate-200 p-6 shadow-sm space-y-5">
        <div>
          <label className="text-xs font-semibold text-slate-600 uppercase block">
            Anthropic Claude API Key {cfg.has_anthropic_key ? `(Đã cấu hình: ${cfg.anthropic_api_key_masked})` : '(Chưa cấu hình — dùng chế độ Extractive)'}
          </label>
          <input
            type="password"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            placeholder="sk-ant-... (để trống nếu giữ nguyên)"
            className="mt-1 w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
          />
        </div>

        <div className="grid sm:grid-cols-2 gap-4">
          <div>
            <label className="text-xs font-semibold text-slate-600 uppercase">Claude Model</label>
            <input
              value={cfg.claude_model}
              onChange={(e) => setCfg({ ...cfg, claude_model: e.target.value })}
              className="mt-1 w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="text-xs font-semibold text-slate-600 uppercase">Rate Limit mặc định (req/giây)</label>
            <input
              type="number"
              step="0.2"
              min="0.2"
              max="5"
              value={cfg.crawl_rate_limit_rps}
              onChange={(e) => setCfg({ ...cfg, crawl_rate_limit_rps: e.target.value })}
              className="mt-1 w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
            />
          </div>
        </div>

        <div className="grid sm:grid-cols-2 gap-4">
          <div>
            <label className="text-xs font-semibold text-slate-600 uppercase">Embedding Model</label>
            <input
              value={cfg.embedding_model}
              onChange={(e) => setCfg({ ...cfg, embedding_model: e.target.value })}
              className="mt-1 w-full border border-slate-300 rounded-lg px-3 py-2 text-sm"
            />
          </div>
          <div className="flex flex-col justify-center space-y-2 pt-3">
            <label className="inline-flex items-center gap-2 text-sm cursor-pointer">
              <input
                type="checkbox"
                checked={cfg.enable_llm_labeling}
                onChange={(e) => setCfg({ ...cfg, enable_llm_labeling: e.target.checked })}
              />
              <span>Bật gán nhãn LLM mặc định</span>
            </label>
            <label className="inline-flex items-center gap-2 text-sm cursor-pointer">
              <input
                type="checkbox"
                checked={cfg.enable_dense_embedding}
                onChange={(e) => setCfg({ ...cfg, enable_dense_embedding: e.target.checked })}
              />
              <span>Bật Dense Embedding (Sentence-Transformers)</span>
            </label>
          </div>
        </div>

        <div className="border-t pt-4">
          <div className="text-xs font-semibold text-slate-600 uppercase mb-2">Nguồn dữ liệu đã tích hợp</div>
          <div className="space-y-2">
            {(cfg.sources || []).map((s: any) => (
              <div key={s.name} className="p-3 rounded-lg bg-slate-50 border text-sm flex justify-between">
                <span className="font-medium text-slate-800">{s.display_name}</span>
                <span className="text-xs text-slate-500">{s.base_url}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="flex items-center justify-end gap-3 pt-2">
          {saved && (
            <span className="text-sm text-emerald-600 inline-flex items-center gap-1">
              <CheckCircle2 className="w-4 h-4" /> Đã lưu cài đặt!
            </span>
          )}
          <button
            type="submit"
            className="inline-flex items-center gap-2 px-5 py-2 rounded-lg bg-blue-600 text-white text-sm font-medium hover:bg-blue-700"
          >
            <Save className="w-4 h-4" /> Lưu cài đặt
          </button>
        </div>
      </form>
    </div>
  )
}
