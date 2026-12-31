import { test, expect, Page } from '@playwright/test'
import fs from 'fs'
import path from 'path'
import { fileURLToPath } from 'url'

const __filename = fileURLToPath(import.meta.url)
const __dirname = path.dirname(__filename)

interface BenchmarkQuestion {
  id: number
  category: string
  style: string
  question: string
  expected_keywords: string[]
  expect_out_of_scope: boolean
  expect_citation: boolean
}

interface PassResult {
  latency_ms: number
  status: number
  answer_text: string
  ui_text: string
  mode: string
  cached: boolean
  cache_backend: string
  citations_count: number
  verification_status: string
  warnings: string[]
  error: string | null
}

interface QuestionReportRow {
  id: number
  category: string
  style: string
  question: string
  expected_keywords: string[]
  expect_out_of_scope: boolean
  expect_citation: boolean
  cold: PassResult
  warm: PassResult
}

const DATA_PATH = path.resolve(__dirname, '../data/chatbox_300_questions.json')
const OUT_JSON_PATH = path.resolve(__dirname, '../../../reports/chatbox_300_results.json')

const QUESTIONS: BenchmarkQuestion[] = JSON.parse(fs.readFileSync(DATA_PATH, 'utf-8'))
const LIMIT = Number(process.env.BENCH_LIMIT || '300')
const CONCURRENCY = Math.max(1, Number(process.env.BENCH_CONCURRENCY || '2'))
const RETEST_IDS = (process.env.BENCH_RETEST_IDS || '')
  .split(',')
  .map((s) => Number(s.trim()))
  .filter((n) => Number.isFinite(n) && n > 0)
const RETEST_SET = new Set<number>(RETEST_IDS)
const TARGET_QUESTIONS = QUESTIONS.slice(0, Math.min(LIMIT, QUESTIONS.length))

function parseSseBody(raw: string): {
  answer_text: string
  mode: string
  cached: boolean
  cache_backend: string
  citations_count: number
  verification_status: string
  warnings: string[]
  error: string | null
} {
  let answerText = ''
  let mode = 'unknown'
  let cached = false
  let cacheBackend = 'miss'
  let citationsCount = 0
  let verificationStatus = 'none'
  let warnings: string[] = []
  let error: string | null = null

  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim()
    if (!trimmed.startsWith('data:')) continue
    const jsonStr = trimmed.slice(5).trim()
    if (!jsonStr || jsonStr === '[DONE]') continue
    try {
      const ev = JSON.parse(jsonStr)
      if (ev.type === 'meta') {
        mode = String(ev.mode || 'unknown')
        cached = Boolean(ev.cached)
        cacheBackend = String(ev.cache_backend || (ev.cached ? 'memory' : 'miss'))
        citationsCount = Array.isArray(ev.citations) ? ev.citations.length : 0
        if (Array.isArray(ev.warnings)) warnings = ev.warnings.map(String)
      } else if (ev.type === 'token' && typeof ev.text === 'string') {
        answerText += ev.text
      } else if (ev.type === 'verification' && ev.verification) {
        verificationStatus = String(ev.verification.status || 'unknown')
        if (Array.isArray(ev.verification.warnings)) {
          warnings = Array.from(new Set([...warnings, ...ev.verification.warnings.map(String)]))
        }
      } else if (ev.type === 'clear_citations') {
        citationsCount = 0
        verificationStatus = 'none'
      } else if (ev.type === 'error') {
        error = String(ev.message || ev.detail || 'SSE error')
      }
    } catch {
      // ignore non-JSON SSE lines
    }
  }
  return {
    answer_text: answerText.trim(),
    mode,
    cached,
    cache_backend: cacheBackend,
    citations_count: citationsCount,
    verification_status: verificationStatus,
    warnings,
    error,
  }
}

async function askOnceOnChatBox(page: Page, question: string): Promise<PassResult> {
  const input = page.getByPlaceholder(/Nhập câu hỏi/i)
  const sendBtn = page.getByRole('button', { name: 'Gửi', exact: true })

  // Tự phục hồi nếu tab trước bị kẹt trạng thái loading/disabled
  const isReady = await input.isEnabled().catch(() => false)
  if (!isReady) {
    await page.reload({ waitUntil: 'domcontentloaded' }).catch(() => {})
    await expect(input).toBeEnabled({ timeout: 30_000 }).catch(() => {})
  }

  const newChatBtn = page.getByRole('button', { name: /Cuộc trò chuyện mới/i })
  if (await newChatBtn.isVisible().catch(() => false)) {
    await newChatBtn.click().catch(() => {})
  }

  await expect(input).toBeEnabled({ timeout: 30_000 })
  await input.fill(question)

  const responsePromise = page.waitForResponse(
    (res) => res.url().includes('/api/chat') && res.request().method() === 'POST',
    { timeout: 90_000 }
  )

  const t0 = Date.now()
  await sendBtn.click()

  let status = 0
  let rawBody = ''
  let errMsg: string | null = null
  try {
    const res = await responsePromise
    status = res.status()
    rawBody = await res.text()
  } catch (e) {
    errMsg = e instanceof Error ? e.message : String(e)
  }

  // Wait until ChatBox finishes streaming and re-enables input
  await expect(input).toBeEnabled({ timeout: 90_000 }).catch(() => {})
  const latencyMs = Date.now() - t0

  const parsed = rawBody
    ? parseSseBody(rawBody)
    : {
        answer_text: '',
        mode: 'error',
        cached: false,
        cache_backend: 'miss',
        citations_count: 0,
        verification_status: 'none',
        warnings: [],
        error: errMsg || `HTTP ${status}`,
      }

  const uiText = await page
    .locator('main')
    .innerText()
    .then((t) => t.slice(0, 1200))
    .catch(() => '')

  return {
    latency_ms: latencyMs,
    status,
    answer_text: parsed.answer_text,
    ui_text: uiText,
    mode: parsed.mode,
    cached: parsed.cached,
    cache_backend: parsed.cache_backend,
    citations_count: parsed.citations_count,
    verification_status: parsed.verification_status,
    warnings: parsed.warnings,
    error: errMsg || parsed.error,
  }
}

test.describe('ChatBox 300-Question E2E Benchmark (Cold vs Redis Warm)', () => {
  test('Run full ChatBox-only E2E benchmark and save results JSON', async ({ browser }) => {
    test.setTimeout(3_600_000) // 60 minutes max for 300x2 browser interactions

    const resultsMap = new Map<number, QuestionReportRow>()
    fs.mkdirSync(path.dirname(OUT_JSON_PATH), { recursive: true })

    // Tự động Resume từ checkpoint nếu có (chỉ bỏ qua câu đã pass cả Cold & Warm)
    if (process.env.BENCH_FRESH !== '1' && fs.existsSync(OUT_JSON_PATH)) {
      try {
        const prev: QuestionReportRow[] = JSON.parse(fs.readFileSync(OUT_JSON_PATH, 'utf-8'))
        for (const row of prev) {
          if (row && row.id && row.cold?.status === 200 && row.warm?.status === 200 && row.cold?.answer_text) {
            resultsMap.set(row.id, row)
          }
        }
        console.log(`[RESUME] Loaded ${resultsMap.size} completed questions from checkpoint.`)
      } catch {
        // ignore corrupt checkpoint
      }
    }

    const pendingQuestions = TARGET_QUESTIONS.filter(
      (q) => !resultsMap.has(q.id) || RETEST_SET.has(q.id)
    )
    let completed = TARGET_QUESTIONS.length - pendingQuestions.length

    const flushCheckpoint = () => {
      const ordered = TARGET_QUESTIONS.map((q) => resultsMap.get(q.id)).filter(Boolean) as QuestionReportRow[]
      fs.writeFileSync(OUT_JSON_PATH, JSON.stringify(ordered, null, 2), 'utf-8')
    }

    // Create CONCURRENCY isolated browser contexts/pages
    const contexts = await Promise.all(
      Array.from({ length: CONCURRENCY }, () => browser.newContext({ viewport: { width: 1366, height: 850 } }))
    )
    const pages = await Promise.all(contexts.map((c) => c.newPage()))
    await Promise.all(
      pages.map(async (p) => {
        await p.goto('/', { waitUntil: 'domcontentloaded' })
        await expect(p.getByPlaceholder(/Nhập câu hỏi/i)).toBeVisible({ timeout: 30_000 })
      })
    )

    let nextIdx = 0
    const worker = async (workerId: number, page: Page) => {
      while (true) {
        const idx = nextIdx++
        if (idx >= pendingQuestions.length) break
        const q = pendingQuestions[idx]
        try {
          const cold = await askOnceOnChatBox(page, q.question)
          const warm = await askOnceOnChatBox(page, q.question)
          resultsMap.set(q.id, { ...q, cold, warm })
          completed++
          if (completed % 10 === 0 || completed === TARGET_QUESTIONS.length) {
            flushCheckpoint()
            console.log(
              `[W${workerId}] Progress ${completed}/${TARGET_QUESTIONS.length} | Q#${q.id} cold=${cold.latency_ms}ms (${cold.mode}) -> warm=${warm.latency_ms}ms (${warm.cache_backend})`
            )
          }
        } catch (err) {
          const msg = err instanceof Error ? err.message : String(err)
          console.log(`[W${workerId}] Recovering error on Q#${q.id}: ${msg.slice(0, 120)}`)
          await page.goto('/', { waitUntil: 'domcontentloaded' }).catch(() => {})
          const errRes: PassResult = {
            latency_ms: 0,
            status: 0,
            answer_text: '',
            ui_text: '',
            mode: 'error',
            cached: false,
            cache_backend: 'miss',
            citations_count: 0,
            verification_status: 'none',
            warnings: [],
            error: msg,
          }
          resultsMap.set(q.id, { ...q, cold: errRes, warm: errRes })
          completed++
          flushCheckpoint()
        }
      }
    }

    await Promise.all(pages.map((p, i) => worker(i + 1, p)))
    await Promise.all(contexts.map((c) => c.close()))

    flushCheckpoint()
    expect(resultsMap.size).toBe(TARGET_QUESTIONS.length)
  })
})
