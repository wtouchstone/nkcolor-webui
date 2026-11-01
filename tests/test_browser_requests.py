import json
from pathlib import Path
import shutil
import subprocess

import pytest


STATIC = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "nkcolor_webui"
    / "static"
)
API_CLIENT = STATIC / "api-client.js"
LATEST_REQUEST = STATIC / "latest-request.js"
NODE = shutil.which("node")


def run_javascript(expression):
    script = """
const fs = require('fs');
const vm = require('vm');
const context = {globalThis: {}};
vm.createContext(context);
vm.runInContext(fs.readFileSync(%s, 'utf8'), context);
vm.runInContext(fs.readFileSync(%s, 'utf8'), context);
globalThis.NkcolorApiClient = context.globalThis.NkcolorApiClient;
globalThis.NkcolorLatestRequest = context.globalThis.NkcolorLatestRequest;
(async () => {
  let answer;
  try { answer = {ok: true, value: await (%s)}; }
  catch (error) {
    answer = {
      ok: false,
      name: error.name,
      message: error.message,
      status: error.status,
      sequence: error.sequence,
      causeName: error.cause && error.cause.name,
    };
  }
  process.stdout.write(JSON.stringify(answer));
})().catch(error => {
  process.stdout.write(JSON.stringify({ok: false, name: error.name, message: error.message}));
});
""" % (
        json.dumps(str(API_CLIENT)),
        json.dumps(str(LATEST_REQUEST)),
        expression,
    )
    completed = subprocess.run(
        [NODE, "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


pytestmark = pytest.mark.skipif(NODE is None, reason="Node is required")


def test_api_client_preserves_get_post_json_and_ui_hooks():
    result = run_javascript(
        """(async () => {
          const calls = [], work = [], metrics = [];
          let time = 10;
          const response = value => ({
            ok: true,
            status: 200,
            statusText: 'OK',
            headers: {get: name => name.toLowerCase() === 'content-type' ? 'application/json; charset=utf-8' : name.toLowerCase() === 'content-length' ? '24' : null},
            json: async () => value,
          });
          const client = new globalThis.NkcolorApiClient.ApiClient({
            fetch: async (path, options) => { calls.push({path, options}); return response({ok: true, work: {active: [path]}}); },
            now: () => time += 5,
            onWork: value => work.push(value),
            onPerformance: (name, duration, bytes) => metrics.push({name, duration, bytes}),
          });
          const first = await client.request('/api/status?v=1');
          const second = await client.request('/api/project/open', {path: '/tmp/roll'});
          return {calls, first, second, work, metrics};
        })()"""
    )

    assert result["ok"] is True
    value = result["value"]
    assert value["calls"][0] == {"path": "/api/status?v=1", "options": {}}
    assert value["calls"][1] == {
        "path": "/api/project/open",
        "options": {
            "method": "POST",
            "headers": {"Content-Type": "application/json"},
            "body": '{"path":"/tmp/roll"}',
        },
    }
    assert value["first"]["ok"] is True
    assert value["second"]["ok"] is True
    assert value["work"] == [
        {"active": ["/api/status?v=1"]},
        {"active": ["/api/project/open"]},
    ]
    assert value["metrics"] == [
        {"name": "GET /api/status", "duration": 5, "bytes": 24},
        {"name": "POST /api/project/open", "duration": 5, "bytes": 24},
    ]


def test_api_client_returns_non_json_response_and_tracks_header_time():
    result = run_javascript(
        """(async () => {
          const metrics = [];
          const response = {
            marker: 'raw-response', ok: true, status: 200, statusText: 'OK',
            headers: {get: name => name.toLowerCase() === 'content-type' ? 'image/jpeg' : name.toLowerCase() === 'content-length' ? '4096' : null},
          };
          let time = 0;
          const client = new globalThis.NkcolorApiClient.ApiClient({
            fetch: async () => response,
            now: () => time += 2,
            onPerformance: (name, duration, bytes) => metrics.push({name, duration, bytes}),
          });
          const value = await client.request('/api/analysis-image.jpg?v=one');
          return {same: value === response, marker: value.marker, metrics};
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "same": True,
            "marker": "raw-response",
            "metrics": [
                {
                    "name": "GET /api/analysis-image.jpg headers",
                    "duration": 2,
                    "bytes": 4096,
                }
            ],
        },
    }


@pytest.mark.parametrize(
    ("body_expression", "expected_message"),
    [
        ("async () => ({error: 'bad input'})", "bad input"),
        ("async () => { throw new SyntaxError('not JSON'); }", "Not Found"),
    ],
)
def test_api_client_reports_http_status_and_error_body(body_expression, expected_message):
    result = run_javascript(
        """(async () => {
          const response = {
            ok: false, status: 404, statusText: 'Not Found',
            headers: {get: () => 'application/json'},
            json: %s,
          };
          const client = new globalThis.NkcolorApiClient.ApiClient({fetch: async () => response, now: () => 0});
          return client.request('/missing');
        })()""" % body_expression
    )

    assert result["ok"] is False
    assert result["name"] == "ApiError"
    assert result["message"] == expected_message
    assert result["status"] == 404


def test_api_client_passes_abort_signal_and_preserves_abort_error():
    result = run_javascript(
        """(async () => {
          const signal = {aborted: true};
          const error = new Error('cancelled'); error.name = 'AbortError';
          const client = new globalThis.NkcolorApiClient.ApiClient({
            fetch: async (_path, options) => { if (options.signal === signal) throw error; },
            now: () => 0,
          });
          return client.request('/api/status', undefined, {signal});
        })()"""
    )

    assert result["ok"] is False
    assert result["name"] == "AbortError"
    assert result["message"] == "cancelled"


def test_latest_request_aborts_and_rejects_the_replaced_request():
    result = run_javascript(
        """(async () => {
          class Controller {
            constructor() { this.signal = {aborted: false}; }
            abort() { this.signal.aborted = true; }
          }
          const latest = new globalThis.NkcolorLatestRequest.LatestRequest({AbortController: Controller});
          let finishFirst;
          const first = latest.run((signal, sequence) => new Promise(resolve => {
            finishFirst = () => resolve({signal, sequence});
          }));
          const second = latest.run(async (signal, sequence) => ({signal, sequence, value: 'new'}));
          const current = await second;
          finishFirst();
          let stale;
          try { await first; }
          catch (error) { stale = {name: error.name, sequence: error.sequence, cause: error.cause}; }
          return {
            current: {aborted: current.signal.aborted, sequence: current.sequence, value: current.value},
            stale,
            sequence: latest.sequence,
            pending: latest.pending,
          };
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "current": {"aborted": False, "sequence": 2, "value": "new"},
            "stale": {"name": "StaleRequestError", "sequence": 1, "cause": None},
            "sequence": 2,
            "pending": False,
        },
    }


def test_latest_request_converts_an_aborted_old_failure_to_stale():
    result = run_javascript(
        """(async () => {
          class Controller {
            constructor() { this.listeners = []; this.signal = {aborted: false, addEventListener: (_name, callback) => this.listeners.push(callback)}; }
            abort() { this.signal.aborted = true; for (const callback of this.listeners) callback(); }
          }
          const latest = new globalThis.NkcolorLatestRequest.LatestRequest({AbortController: Controller});
          const first = latest.run(signal => new Promise((_resolve, reject) => signal.addEventListener('abort', () => {
            const error = new Error('aborted'); error.name = 'AbortError'; reject(error);
          })));
          const second = latest.run(async () => 'current');
          const current = await second;
          let stale;
          try { await first; } catch (error) { stale = {name: error.name, causeName: error.cause && error.cause.name}; }
          return {current, stale};
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "current": "current",
            "stale": {"name": "StaleRequestError", "causeName": "AbortError"},
        },
    }


def test_latest_request_cancel_invalidates_an_operation_that_ignores_abort():
    result = run_javascript(
        """(async () => {
          class Controller {
            constructor() { this.signal = {aborted: false}; }
            abort() { this.signal.aborted = true; }
          }
          const latest = new globalThis.NkcolorLatestRequest.LatestRequest({AbortController: Controller});
          let finish;
          const pending = latest.run(signal => new Promise(resolve => { finish = () => resolve(signal.aborted); }));
          const during = latest.pending;
          latest.cancel();
          finish();
          let failure;
          try { await pending; } catch (error) { failure = {name: error.name, sequence: error.sequence}; }
          return {during, pending: latest.pending, sequence: latest.sequence, failure};
        })()"""
    )

    assert result == {
        "ok": True,
        "value": {
            "during": True,
            "pending": False,
            "sequence": 2,
            "failure": {"name": "StaleRequestError", "sequence": 1},
        },
    }
