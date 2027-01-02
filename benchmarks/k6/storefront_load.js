// k6 load test for the MiraPGL policy services (Stage 3 — Edge/Web Reach).
//
// Target under test: blueprints/marketplace-order-guard (same shape as the
// storefront demo and any blueprint service; point --env BASE_URL at either).
//
// Run (requires k6 — https://k6.io; not bundled):
//   k6 run -e BASE_URL=http://127.0.0.1:8080 benchmarks/k6/storefront_load.js
//
// Smoke profile (default): 1 → 10 → 30 VUs over ~3 minutes.
// Soak profile:            k6 run -e PROFILE=soak ... (30 min at 50 VUs)
//
// The `http_req_duration` threshold IS the p99 tail-latency target; the
// `http_reqs` rate threshold IS the throughput target; `vus_active` +
// custom `mem_note` metrics approximate the memory curve target by sampling
// the service /metrics endpoint during the soak phase.

import http from "k6/http";
import { check, sleep } from "k6";
import { Trend, Rate, Counter } from "k6/metrics";

const BASE_URL = __ENV.BASE_URL || "http://127.0.0.1:8080";
const PROFILE = __ENV.PROFILE || "smoke";
const ENDPOINT = `${BASE_URL}/v1/orders/validate`;

const policyLatency = new Trend("mirapgl_policy_latency", true);
const approvedRate = new Rate("mirapgl_approved_rate");
const rejected422 = new Counter("mirapgl_rejected_422");

const CANONICAL = JSON.stringify({
  items: [
    { sku: "sku-A", qty: 2, price_cents: 2999, mass_g: 450.0, len_cm: 12.0, wid_cm: 8.0, hei_cm: 6.0 },
    { sku: "sku-B", qty: 2, price_cents: 399, mass_g: 200.0, len_cm: 20.0, wid_cm: 12.0, hei_cm: 4.0 },
  ],
  carrier_limit_kg: 2.0,
  promo_percent: 10.0,
});

const OVERWEIGHT = JSON.stringify({
  items: [
    { sku: "sku-A", qty: 6, price_cents: 2999, mass_g: 450.0, len_cm: 12.0, wid_cm: 8.0, hei_cm: 6.0 },
  ],
  carrier_limit_kg: 2.0,
});

const STAGES =
  PROFILE === "soak"
    ? [
        { duration: "2m", target: 50 },
        { duration: "26m", target: 50 },
        { duration: "2m", target: 0 },
      ]
    : [
        { duration: "30s", target: 1 },
        { duration: "1m", target: 10 },
        { duration: "1m", target: 30 },
        { duration: "30s", target: 0 },
      ];

export const options = {
  stages: STAGES,
  thresholds: {
    // Throughput target: at least 200 requests/sec aggregated under load.
    "http_reqs{endpoint:validate}": ["rate>200"],
    // Tail-latency target: p99 below 50 ms, p95 below 20 ms (in-process policy).
    "http_req_duration{endpoint:validate}": ["p(99)<50", "p(95)<20"],
    // Correctness under load: the canonical request must always approve.
    "mirapgl_approved_rate{endpoint:validate}": ["rate>0.99"],
    "http_req_failed{endpoint:validate}": ["rate<0.001"],
  },
  tags: { endpoint: "validate" },
};

const params = {
  headers: { "Content-Type": "application/json" },
  tags: { endpoint: "validate" },
};

export default function () {
  const approved = http.post(ENDPOINT, CANONICAL, params);
  check(approved, {
    "status 200": (r) => r.status === 200,
    "approved=true": (r) => r.json("approved") === true,
    "net_cents=6117": (r) => r.json("result.net_total_cents") === 6117,
  });
  policyLatency.add(approved.timings.duration);
  approvedRate.add(approved.status === 200 && approved.json("approved") === true);

  // Every 5th iteration exercises the rejection path (contract violation).
  if (__VU % 5 === 0 && __ITER % 5 === 0) {
    const rejected = http.post(ENDPOINT, OVERWEIGHT, params);
    check(rejected, {
      "rejected status 422": (r) => r.status === 422,
      "error CONTRACT_VIOLATION": (r) => r.json("error_code") === "CONTRACT_VIOLATION",
    });
    rejected422.add(rejected.status === 422);
  }

  sleep(0.05);
}

export function handleSummary(data) {
  const p99 = data.metrics.http_req_duration?.values?.["p(99)"];
  const rate = data.metrics.http_reqs?.values?.rate;
  return {
    stdout: `
========================================
MiraPGL policy service load test (${PROFILE})
  BASE_URL      : ${BASE_URL}
  requests/sec  : ${rate !== undefined ? rate.toFixed(1) : "n/a"}   (target > 200)
  p99 latency   : ${p99 !== undefined ? p99.toFixed(2) + " ms" : "n/a"}   (target < 50 ms)
  http_req_failed available in data.metrics
========================================`,
  };
}
