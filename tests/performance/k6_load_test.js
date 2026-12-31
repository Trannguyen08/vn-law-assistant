import http from 'k6/http'
import { check, group, sleep } from 'k6'
import { Rate, Trend } from 'k6/metrics'

const BASE_URL = __ENV.BASE_URL || 'http://127.0.0.1:8000'
const ADMIN_TOKEN = __ENV.ADMIN_TOKEN || 'admin123'
const SCENARIO = (__ENV.SCENARIO || 'load').toLowerCase()

const errorRate = new Rate('legalvn_error_rate')
const calcLatency = new Trend('legalvn_calculator_ms', true)
const updatesLatency = new Trend('legalvn_updates_ms', true)

const SCENARIOS = {
  smoke: {
    executor: 'constant-vus',
    vus: 1,
    duration: '15s',
  },
  load: {
    executor: 'ramping-vus',
    startVUs: 0,
    stages: [
      { duration: '15s', target: 15 },
      { duration: '30s', target: 30 },
      { duration: '15s', target: 0 },
    ],
    gracefulRampDown: '5s',
  },
  stress: {
    executor: 'ramping-vus',
    startVUs: 0,
    stages: [
      { duration: '15s', target: 25 },
      { duration: '30s', target: 60 },
      { duration: '15s', target: 100 },
      { duration: '15s', target: 0 },
    ],
    gracefulRampDown: '10s',
  },
}

export const options = {
  scenarios: {
    default: SCENARIOS[SCENARIO] || SCENARIOS.load,
  },
  thresholds: {
    http_req_failed: ['rate<0.01'],
    legalvn_error_rate: ['rate<0.01'],
    'http_req_duration{endpoint:health}': ['p(95)<500'],
    'http_req_duration{endpoint:updates}': ['p(95)<1500'],
    'http_req_duration{endpoint:calculator}': ['p(95)<1500'],
    'http_req_duration{endpoint:chat}': ['p(95)<5000'],
  },
}

export default function () {
  const jsonHeaders = { 'Content-Type': 'application/json' }

  group('Health & Public Updates', () => {
    const resHealth = http.get(`${BASE_URL}/api/health`, {
      tags: { endpoint: 'health' },
    })
    const okHealth = check(resHealth, {
      'health is 200': (r) => r.status === 200,
      'db connected': (r) => {
        try {
          return r.json('db_connected') === true
        } catch {
          return false
        }
      },
    })
    errorRate.add(!okHealth)

    const resUpdates = http.get(`${BASE_URL}/api/public/updates?page=1&page_size=12`, {
      tags: { endpoint: 'updates' },
    })
    updatesLatency.add(resUpdates.timings.duration)
    const okUpdates = check(resUpdates, {
      'updates is 200': (r) => r.status === 200,
      'updates has items array': (r) => {
        try {
          return Array.isArray(r.json('items'))
        } catch {
          return false
        }
      },
    })
    errorRate.add(!okUpdates)
  })

  group('Legal Calculators Fast-Path', () => {
    const pitPayload = JSON.stringify({ gross_salary: 30000000, dependents: 1 })
    const resPit = http.post(`${BASE_URL}/api/tools/calculate/pit`, pitPayload, {
      headers: jsonHeaders,
      tags: { endpoint: 'calculator' },
    })
    calcLatency.add(resPit.timings.duration)
    const okPit = check(resPit, {
      'PIT calc is 200': (r) => r.status === 200,
      'PIT total_amount > 0': (r) => {
        try {
          return Number(r.json('total_amount')) > 0
        } catch {
          return false
        }
      },
    })
    errorRate.add(!okPit)
  })

  group('Admin Auth Check & Chat Out-of-Scope', () => {
    const resAdmin = http.get(`${BASE_URL}/api/dashboard/summary`, {
      headers: { 'X-Admin-Token': ADMIN_TOKEN },
      tags: { endpoint: 'admin_summary' },
    })
    const okAdmin = check(resAdmin, {
      'admin summary 200': (r) => r.status === 200,
    })
    errorRate.add(!okAdmin)

    const chatPayload = JSON.stringify({
      question: 'Cách nấu phở bò Hà Nội ngon nhất là gì?',
      history: [],
      top_k: 5,
    })
    const resChat = http.post(`${BASE_URL}/api/chat/ask`, chatPayload, {
      headers: jsonHeaders,
      tags: { endpoint: 'chat' },
    })
    const okChat = check(resChat, {
      'chat stream 200': (r) => r.status === 200,
      'chat contains SSE done event': (r) => r.body && r.body.includes('"type": "done"'),
    })
    errorRate.add(!okChat)
  })

  sleep(0.5)
}

export function handleSummary(data) {
  return {
    stdout: `\n=== LegalVN k6 Summary (${SCENARIO}) ===\nRequests: ${data.metrics.http_reqs?.values?.count || 0} | Failed rate: ${((data.metrics.http_req_failed?.values?.rate || 0) * 100).toFixed(2)}% | P95 duration: ${(data.metrics.http_req_duration?.values?.['p(95)'] || 0).toFixed(1)} ms\n`,
    'reports/k6-summary.json': JSON.stringify(data, null, 2),
  }
}
