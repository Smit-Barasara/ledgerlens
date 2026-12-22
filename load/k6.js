import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  vus: 50,
  duration: "60s",
  thresholds: {
    http_req_duration: ["p(95)<300"],
    http_req_failed: ["rate<0.01"],
  },
};

const BASE_URL = __ENV.BASE_URL || "http://localhost:8000";

export default function () {
  const live = http.get(`${BASE_URL}/api/v1/health/live`);
  check(live, { "health live 200": (r) => r.status === 200 });

  if (__ENV.SESSION_COOKIE) {
    const headers = { Cookie: `ll_access=${__ENV.SESSION_COOKIE}` };
    const docs = http.get(`${BASE_URL}/api/v1/documents?limit=25`, { headers });
    check(docs, { "docs list 200": (r) => r.status === 200 });
    const metrics = http.get(`${BASE_URL}/api/v1/metrics/summary`, { headers });
    check(metrics, { "metrics 200": (r) => r.status === 200 });
  }
  sleep(0.5);
}
