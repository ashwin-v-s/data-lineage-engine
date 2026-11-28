// k6 capacity ladder for the Kairos API.
//
// This is the k6 counterpart of scripts/load_test.py: it ramps simultaneous
// users through the read-only endpoints and fails the run when latency or error
// thresholds are crossed. k6 gives more accurate timing than the Python client
// because its HTTP engine is native, so use this one for numbers you intend to
// publish.
//
// Usage:
//   k6 run -e BASE_URL=https://<deployment>/api/v1 -e TOKEN="$KAIROS_TEST_USER_TOKEN" \
//     scripts/load/k6_kairos.js
//
// Optional:
//   -e ASSET_ID=<uuid>   lineage target (otherwise discovered from /catalog)
//   -e SCENARIO=mixed|catalog|lineage|health   (default: mixed)
//
// Note: the default ladder ends at 50 virtual users. Raise the last stage only
// after you have seen a clean run, so a capacity test never becomes an outage.

import http from 'k6/http';
import { check, sleep, group } from 'k6';
import { Trend, Rate, Counter } from 'k6/metrics';

const BASE = (__ENV.BASE_URL || 'http://127.0.0.1:8000/api/v1').replace(/\/$/, '');
const TOKEN = __ENV.TOKEN || '';
const SCENARIO = __ENV.SCENARIO || 'mixed';
const ASSET_ID = __ENV.ASSET_ID || '';

const catalogLatency = new Trend('kairos_catalog_ms', true);
const lineageLatency = new Trend('kairos_lineage_ms', true);
const serverErrors = new Counter('kairos_server_errors');
const serverErrorRate = new Rate('kairos_server_error_rate');

export const options = {
  scenarios: {
    capacity: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '15s', target: 1 },
        { duration: '30s', target: 5 },
        { duration: '30s', target: 10 },
        { duration: '30s', target: 25 },
        { duration: '30s', target: 50 },
        { duration: '15s', target: 0 },
      ],
      gracefulRampDown: '10s',
    },
  },
  thresholds: {
    // A capacity test fails when the API starts failing or gets slow.
    http_req_failed: ['rate<0.01'],
    kairos_server_error_rate: ['rate<0.01'],
    kairos_catalog_ms: ['p(95)<2000'],
    kairos_lineage_ms: ['p(95)<1500'],
  },
};

export function setup() {
  if (!TOKEN) {
    throw new Error('TOKEN is required: pass -e TOKEN=<supabase access token or api key>');
  }
  const headers = { Authorization: `Bearer ${TOKEN}`, Accept: 'application/json' };
  const health = http.get(`${BASE}/health`, { headers, tags: { endpoint: 'health' } });
  if (health.status !== 200) {
    throw new Error(`health check failed: HTTP ${health.status} ${health.body}`);
  }

  let assetId = ASSET_ID;
  if (!assetId && (SCENARIO === 'mixed' || SCENARIO === 'lineage')) {
    const catalog = http.get(`${BASE}/catalog?limit=1`, { headers });
    if (catalog.status === 200) {
      const body = catalog.json();
      if (body && body.assets && body.assets.length) {
        assetId = body.assets[0].id;
      }
    }
  }
  if (!assetId && SCENARIO === 'lineage') {
    throw new Error('could not resolve an asset id; pass -e ASSET_ID=<uuid>');
  }
  return { assetId };
}

export default function (data) {
  const headers = { Authorization: `Bearer ${TOKEN}`, Accept: 'application/json' };

  const callCatalog = () => {
    const response = http.get(`${BASE}/catalog?limit=100`, {
      headers,
      tags: { endpoint: 'catalog' },
    });
    catalogLatency.add(response.timings.duration);
    record(response, 'catalog');
  };

  const callLineage = () => {
    const response = http.get(`${BASE}/assets/${data.assetId}/lineage`, {
      headers,
      tags: { endpoint: 'lineage' },
    });
    lineageLatency.add(response.timings.duration);
    record(response, 'lineage');
  };

  if (SCENARIO === 'catalog') {
    callCatalog();
  } else if (SCENARIO === 'lineage') {
    callLineage();
  } else if (SCENARIO === 'health') {
    const response = http.get(`${BASE}/health`, { headers, tags: { endpoint: 'health' } });
    record(response, 'health');
  } else {
    group('catalog', callCatalog);
    group('lineage', callLineage);
    const response = http.get(`${BASE}/health`, { headers, tags: { endpoint: 'health' } });
    record(response, 'health');
  }

  sleep(Math.random() * 0.2);
}

function record(response, endpoint) {
  const failed = response.status === 0 || response.status >= 500;
  serverErrorRate.add(failed);
  if (failed) {
    serverErrors.add(1);
  }
  check(response, {
    [`${endpoint} status is 2xx`]: (r) => r.status >= 200 && r.status < 300,
  });
}
