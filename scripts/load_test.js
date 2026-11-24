import http from 'k6/http';
import { check, sleep } from 'k6';

export const options = {
  stages: [
    { duration: '30s', target: 20 },
    { duration: '2m', target: 50 },
    { duration: '30s', target: 0 },
  ],
  thresholds: {
    http_req_duration: ['p(95)<1500'],
    http_req_failed: ['rate<0.01'],
  },
};

const BASE = __ENV.BASE_URL || 'http://127.0.0.1:8200';
const TOKEN = __ENV.ALPHAFORGE_API_TOKEN || '';
const HEADERS = TOKEN ? { Authorization: `Bearer ${TOKEN}` } : {};

const CODE = `def initialize(context):
    context.set_universe(["600000.SH", "000001.SZ"])
    context.set_warmup(20)

def handle_data(context, data):
    bars = get_history(21, "1d", "close", "600000.SH")
    if len(bars) < 21:
        return
    score = float(bars["close"].iloc[-1]) / float(bars["close"].iloc[0]) - 1
    order_target_percent("600000.SH", 0.5 if score > 0 else 0.0, reason="load")
`;

export default function () {
  const reads = [
    http.get(`${BASE}/api/strategy/`, { headers: HEADERS }),
    http.get(`${BASE}/api/markets/catalog`, { headers: HEADERS }),
    http.get(`${BASE}/api/backtest/runs?limit=20`, { headers: HEADERS }),
  ];
  reads.forEach((res) =>
    check(res, { 'read 2xx': (r) => r.status >= 200 && r.status < 300 })
  );

  if (__ITER % 10 === 0) {
    const compiled = http.post(
      `${BASE}/api/agent/v1/strategy-sources/compile`,
      JSON.stringify({ code: CODE, market: 'cn_a', interval: '1d', params: {} }),
      { headers: { ...HEADERS, 'Content-Type': 'application/json' } }
    );
    check(compiled, { 'compile 2xx': (r) => r.status >= 200 && r.status < 300 });
  }
  sleep(1);
}
