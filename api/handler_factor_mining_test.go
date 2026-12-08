package api

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"

	"nofx/crypto"
	"nofx/logger"
)

func factorMiningTestRouter() *gin.Engine {
	gin.SetMode(gin.TestMode)
	r := gin.New()
	s := &Server{}
	r.GET("/api/factor-mining/overview", s.handleFactorMiningOverview)
	r.GET("/api/factor-mining/runs", s.handleFactorMiningRuns)
	r.GET("/api/factor-mining/llm-config", s.handleGetFactorMiningLLMConfig)
	r.PUT("/api/factor-mining/llm-config", s.handleUpdateFactorMiningLLMConfig)
	return r
}

func writeFactorMiningTestFile(t *testing.T, dir, name, data string) {
	t.Helper()
	path := filepath.Join(dir, name)
	if err := os.MkdirAll(filepath.Dir(path), 0755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(data), 0644); err != nil {
		t.Fatal(err)
	}
}

func factorMiningTestGet(t *testing.T, r *gin.Engine, path string) map[string]json.RawMessage {
	t.Helper()
	rec := httptest.NewRecorder()
	r.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, path, nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("GET %s: %d %s", path, rec.Code, rec.Body.String())
	}
	var body map[string]json.RawMessage
	if err := json.Unmarshal(rec.Body.Bytes(), &body); err != nil {
		t.Fatal(err)
	}
	return body
}

func assertFactorMiningJSON(t *testing.T, got []byte, want string) {
	t.Helper()
	decode := func(data []byte) any {
		d := json.NewDecoder(bytes.NewReader(data))
		d.UseNumber()
		var value any
		if err := d.Decode(&value); err != nil {
			t.Fatal(err)
		}
		return value
	}
	if !reflect.DeepEqual(decode(got), decode([]byte(want))) {
		t.Fatalf("got %s, want %s", got, want)
	}
}

func TestFactorMiningOverviewComplete(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("FACTOR_MINING_DIR", dir)
	files := map[string]string{
		"status.json":          `{"running":true,"future":{"large_id":9007199254740993}}`,
		"crypto/zoo.json":      `{"factors":[{"expr":"Mean($close,5)","new_metric":0.1234567890123456789}]}`,
		"us/zoo.json":          `{"factors":[],"schema_version":42}`,
		"hk/zoo.json":          `{"factors":[],"market":"hk"}`,
		"crypto/ensemble.json": `{"horizons":{"3":{"curve":{"val":[["2026-10-18",1.25]]}}}}`,
		"us/ensemble.json":     `{"future_field":[null,true,"值"]}`,
		"hk/ensemble.json":     `{"horizons":{"5":null}}`,
	}
	for name, data := range files {
		writeFactorMiningTestFile(t, dir, name, data)
	}
	files["crypto/zoo.json"] = `{"factors":[{"expr":"Mean($close,5)","new_metric":0.1234567890123456789}],"factors_total":1,"factors_returned":1}`
	files["us/zoo.json"] = `{"factors":[],"schema_version":42,"factors_total":0,"factors_returned":0}`
	files["hk/zoo.json"] = `{"factors":[],"market":"hk","factors_total":0,"factors_returned":0}`
	body := factorMiningTestGet(t, factorMiningTestRouter(), "/api/factor-mining/overview")
	assertFactorMiningJSON(t, body["status"], files["status.json"])
	for _, group := range []string{"zoo", "ensemble"} {
		var markets map[string]json.RawMessage
		if err := json.Unmarshal(body[group], &markets); err != nil {
			t.Fatal(err)
		}
		for _, market := range []string{"crypto", "us", "hk"} {
			assertFactorMiningJSON(t, markets[market], files[market+"/"+group+".json"])
		}
	}
}

func TestFactorMiningOverviewMissing(t *testing.T) {
	t.Setenv("FACTOR_MINING_DIR", filepath.Join(t.TempDir(), "not-created"))
	body := factorMiningTestGet(t, factorMiningTestRouter(), "/api/factor-mining/overview")
	assertFactorMiningJSON(t, body["status"], `null`)
	assertFactorMiningJSON(t, body["zoo"], `{"crypto":null,"us":null,"hk":null}`)
	assertFactorMiningJSON(t, body["ensemble"], `{"crypto":null,"us":null,"hk":null}`)
	assertFactorMiningJSON(t, body["qlib"], `{"crypto":null,"us":null,"hk":null}`)
}

func TestFactorMiningOverviewQlib(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("FACTOR_MINING_DIR", dir)
	cryptoQlib := `{"market":"crypto","horizon":3,"qlib_version":"0.9.6","models":[{"name":"LGBModel","val_neutral":{"rank_ic":0.041,"nw_t":3.2,"ls_sharpe":1.4}}]}`
	hkQlib := `{"market":"hk","horizon":5,"models":[]}`
	writeFactorMiningTestFile(t, dir, "status.json", `{"running":false}`)
	writeFactorMiningTestFile(t, dir, "crypto/qlib_summary.json", cryptoQlib)
	writeFactorMiningTestFile(t, dir, "hk/qlib_summary.json", hkQlib)

	body := factorMiningTestGet(t, factorMiningTestRouter(), "/api/factor-mining/overview")
	assertFactorMiningJSON(t, body["status"], `{"running":false}`)
	assertFactorMiningJSON(t, body["zoo"], `{"crypto":null,"us":null,"hk":null}`)
	assertFactorMiningJSON(t, body["ensemble"], `{"crypto":null,"us":null,"hk":null}`)

	var qlibMarkets map[string]json.RawMessage
	if err := json.Unmarshal(body["qlib"], &qlibMarkets); err != nil {
		t.Fatal(err)
	}
	assertFactorMiningJSON(t, qlibMarkets["crypto"], cryptoQlib)
	assertFactorMiningJSON(t, qlibMarkets["us"], `null`)
	assertFactorMiningJSON(t, qlibMarkets["hk"], hkQlib)
}

func TestFactorMiningOverviewCorruptFiles(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("FACTOR_MINING_DIR", dir)
	var logs bytes.Buffer
	oldOutput := logger.Log.Out
	logger.Log.SetOutput(&logs)
	t.Cleanup(func() { logger.Log.SetOutput(oldOutput) })
	files := map[string]string{
		"status.json":          `{"partial":`,
		"crypto/zoo.json":      `{"ok":true} {"extra":true}`,
		"us/zoo.json":          "",
		"crypto/ensemble.json": `not JSON`,
		"us/ensemble.json":     `{"intact":true}`,
	}
	for name, data := range files {
		writeFactorMiningTestFile(t, dir, name, data)
	}
	body := factorMiningTestGet(t, factorMiningTestRouter(), "/api/factor-mining/overview")
	assertFactorMiningJSON(t, body["status"], `null`)
	assertFactorMiningJSON(t, body["zoo"], `{"crypto":null,"us":null,"hk":null}`)
	assertFactorMiningJSON(t, body["ensemble"], `{"crypto":null,"us":{"intact":true},"hk":null}`)
	if count := strings.Count(logs.String(), "Invalid JSON in"); count != 4 {
		t.Fatalf("want one warning per corrupt file, got %d: %s", count, logs.String())
	}
}

func TestFactorMiningZooSizeLimits(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("FACTOR_MINING_DIR", dir)
	// A valid zoo above the legacy limit must reach all markets in overview.
	large := `{"market":"test","factors":[{"id":"large","status":"candidate","ic_monthly":[["` + strings.Repeat("x", factorMiningMaxFileSize) + `",0.1]]}]}`
	for _, market := range []string{"crypto", "us", "hk"} {
		writeFactorMiningTestFile(t, dir, market+"/zoo.json", large)
	}
	body := factorMiningTestGet(t, factorMiningTestRouter(), "/api/factor-mining/overview")
	assertFactorMiningJSON(t, body["zoo"], `{"crypto":{"market":"test","factors":[{"id":"large","status":"candidate"}],"factors_total":1,"factors_returned":1},"us":{"market":"test","factors":[{"id":"large","status":"candidate"}],"factors_total":1,"factors_returned":1},"hk":{"market":"test","factors":[{"id":"large","status":"candidate"}],"factors_total":1,"factors_returned":1}}`)
	path := filepath.Join(factorMiningDir(), "crypto", "zoo.json")
	// A sparse file exercises the 128 MiB guard without allocating that payload.
	if err := os.Truncate(path, factorMiningMaxZooFileSize+1); err != nil {
		t.Fatal(err)
	}
	if got := readFactorMiningZoo(path); got != nil {
		t.Fatal("zoo above 128 MiB should return nil")
	}
}

func TestFactorMiningZooTrimming(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("FACTOR_MINING_DIR", dir)
	factors := make([]map[string]any, 0)
	want := make(map[string]bool)
	full := make(map[string]bool)
	add := func(id, status string, horizon int, val, train, forward any, keep, complete bool) {
		factors = append(factors, map[string]any{
			"id": id, "status": status, "horizon": horizon,
			"val": val, "train": train, "forward": forward,
			"ic_monthly": []any{[]any{"2026-01", 0.1}},
			"future":     json.RawMessage(`{"large_id":9007199254740993}`),
		})
		if keep {
			want[id] = true
		}
		full[id] = complete
	}
	// Neither accepted nor nonempty forward entries consume the per-group cap.
	for i := 0; i < 160; i++ {
		add(fmt.Sprintf("accepted-%03d", i), "accepted", 1, nil, nil, nil, true, true)
		add(fmt.Sprintf("forward-%03d", i), "rejected", 1, nil, nil, map[string]any{"verdict": "pending"}, true, true)
	}
	add("forward-curve", "candidate", 1, nil, nil, map[string]any{"curve": []any{}}, true, true)
	// Equal scores straddle the cut: ascending IDs must win even in reverse input.
	for _, horizon := range []int{1, 3, 7} {
		for _, status := range []string{"candidate", "redundant", "rejected"} {
			for i := 169; i >= 0; i-- {
				var forward any
				if i%2 == 0 {
					forward = map[string]any{} // Empty forward is not exempt.
				}
				add(fmt.Sprintf("h%d-%s-%03d", horizon, status, i), status, horizon,
					map[string]any{"t": -5}, map[string]any{"t": 1000 - i}, forward, i < 150, false)
			}
		}
	}
	// Verify descending scores, train fallback, null t, and missing scores last.
	for i := 0; i < 148; i++ {
		add(fmt.Sprintf("ranked-%03d", i), "candidate", 10, map[string]any{"t": 100 + i}, nil, nil, true, false)
	}
	add("z-train", "candidate", 10, nil, map[string]any{"t": -10}, nil, true, false)
	add("a-val", "candidate", 10, map[string]any{"t": -20}, map[string]any{"t": 1000}, nil, false, false)
	add("null-val-t", "candidate", 10, map[string]any{"t": nil}, map[string]any{"t": -5}, nil, true, false)
	add("a-missing", "candidate", 10, nil, nil, nil, false, false)
	// An under-cap group keeps every entry and still strips monthly history.
	add("fallback-null", "rejected", 20, nil, nil, nil, true, false)
	add("fallback-train", "rejected", 20, map[string]any{"t": nil}, map[string]any{"t": 0}, nil, true, false)
	zoo := map[string]any{
		"market": "crypto", "generated_at": "2026-10-24",
		"split":    map[string]any{"holdout_sealed": true},
		"horizons": map[string]any{"1": map[string]any{"trials": 9000, "accepted": 160}},
		"future":   json.RawMessage(`{"large_id":9007199254740993}`),
		"factors":  factors,
	}
	data, err := json.Marshal(zoo)
	if err != nil {
		t.Fatal(err)
	}
	writeFactorMiningTestFile(t, dir, "crypto/zoo.json", string(data))
	path := filepath.Join(factorMiningDir(), "crypto", "zoo.json")
	got := readFactorMiningZoo(path)
	var result struct {
		Factors         []map[string]json.RawMessage `json:"factors"`
		FactorsTotal    int                          `json:"factors_total"`
		FactorsReturned int                          `json:"factors_returned"`
	}
	if err := json.Unmarshal(got, &result); err != nil {
		t.Fatal(err)
	}
	if result.FactorsTotal != len(factors) || result.FactorsReturned != len(want) || len(result.Factors) != len(want) {
		t.Fatalf("counts: total=%d returned=%d len=%d, want total=%d returned=%d", result.FactorsTotal, result.FactorsReturned, len(result.Factors), len(factors), len(want))
	}
	next := 0
	for _, factor := range result.Factors {
		var id string
		if err := json.Unmarshal(factor["id"], &id); err != nil {
			t.Fatal(err)
		}
		for next < len(factors) && !want[factors[next]["id"].(string)] {
			next++
		}
		if next == len(factors) || id != factors[next]["id"] {
			t.Fatalf("unexpected factor/order: %s at %d", id, next)
		}
		original := factors[next]
		next++
		if !full[id] {
			delete(original, "ic_monthly")
		}
		expected, err := json.Marshal(original)
		if err != nil {
			t.Fatal(err)
		}
		actual, err := json.Marshal(factor)
		if err != nil {
			t.Fatal(err)
		}
		assertFactorMiningJSON(t, actual, string(expected))
	}
	var returned map[string]json.RawMessage
	if err := json.Unmarshal(got, &returned); err != nil {
		t.Fatal(err)
	}
	for _, key := range []string{"market", "generated_at", "split", "horizons", "future"} {
		expected, err := json.Marshal(zoo[key])
		if err != nil {
			t.Fatal(err)
		}
		assertFactorMiningJSON(t, returned[key], string(expected))
	}
	for i := 0; i < 5; i++ {
		again, err := trimFactorMiningZoo(data)
		if err != nil || !bytes.Equal(got, again) {
			t.Fatalf("trimming is not deterministic: %v", err)
		}
	}
	unchanged, err := os.ReadFile(path)
	if err != nil || !bytes.Equal(data, unchanged) {
		t.Fatalf("source file changed: %v", err)
	}
}

func TestFactorMiningZooCacheInvalidation(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("FACTOR_MINING_DIR", dir)
	writeFactorMiningTestFile(t, dir, "crypto/zoo.json", `{"market":"crypto","factors":[]}`)
	path := filepath.Join(factorMiningDir(), "crypto", "zoo.json")
	first := readFactorMiningZoo(path)
	cached := readFactorMiningZoo(path)
	if len(first) == 0 || &first[0] != &cached[0] {
		t.Fatal("unchanged zoo did not reuse cached JSON")
	}
	info, err := os.Stat(path)
	if err != nil {
		t.Fatal(err)
	}
	// Same size, different mtime must invalidate.
	writeFactorMiningTestFile(t, dir, "crypto/zoo.json", `{"market":"edited","factors":[]}`)
	changedTime := info.ModTime().Add(time.Second)
	if err := os.Chtimes(path, changedTime, changedTime); err != nil {
		t.Fatal(err)
	}
	second := readFactorMiningZoo(path)
	assertFactorMiningJSON(t, second, `{"market":"edited","factors":[],"factors_total":0,"factors_returned":0}`)
	// Same mtime, different size must also invalidate.
	writeFactorMiningTestFile(t, dir, "crypto/zoo.json", `{"market":"larger update","factors":[]}`)
	if err := os.Chtimes(path, changedTime, changedTime); err != nil {
		t.Fatal(err)
	}
	assertFactorMiningJSON(t, readFactorMiningZoo(path), `{"market":"larger update","factors":[],"factors_total":0,"factors_returned":0}`)
	// Corrupt or missing files cannot serve stale cached responses.
	writeFactorMiningTestFile(t, dir, "crypto/zoo.json", `{"factors":`)
	if got := readFactorMiningZoo(path); got != nil {
		t.Fatalf("invalid JSON returned %s, want nil", got)
	}
	writeFactorMiningTestFile(t, dir, "crypto/zoo.json", `{"factors":[]}`)
	if readFactorMiningZoo(path) == nil {
		t.Fatal("corrected JSON was not loaded")
	}
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	if got := readFactorMiningZoo(path); got != nil {
		t.Fatal("missing zoo should return nil")
	}
}

func TestFactorMiningRunsLimitAndOrder(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("FACTOR_MINING_DIR", dir)
	var data strings.Builder
	for i := 0; i < 550; i++ {
		at := time.Date(2026, 10, 1, 0, i, 0, 0, time.UTC).Format(time.RFC3339)
		fmt.Fprintf(&data, "{\"run_id\":%d,\"started_at\":%q}\n", i, at)
	}
	writeFactorMiningTestFile(t, dir, "runs.jsonl", data.String())
	r := factorMiningTestRouter()
	for _, tc := range []struct {
		query string
		count int
	}{
		{"", 50}, {"?limit=1", 1}, {"?limit=3", 3}, {"?limit=500", 500},
		{"?limit=999", 500}, {"?limit=0", 50}, {"?limit=-2", 50},
		{"?limit=bad", 50}, {"?limit=1.5", 50}, {"?limit=", 50},
		{"?limit=999999999999999999999999999999", 50},
	} {
		t.Run(tc.query, func(t *testing.T) {
			body := factorMiningTestGet(t, r, "/api/factor-mining/runs"+tc.query)
			var runs []map[string]json.RawMessage
			if err := json.Unmarshal(body["runs"], &runs); err != nil {
				t.Fatal(err)
			}
			if len(runs) != tc.count {
				t.Fatalf("got %d runs, want %d", len(runs), tc.count)
			}
			for i, run := range runs {
				if string(run["run_id"]) != fmt.Sprint(549-i) {
					t.Fatalf("run %d: got %s, want %d", i, run["run_id"], 549-i)
				}
			}
		})
	}
}

func TestFactorMiningRunsBadLinesAndTail(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("FACTOR_MINING_DIR", dir)
	r := factorMiningTestRouter()
	for _, ending := range []string{"", "\n", "\r\n"} {
		t.Run(fmt.Sprintf("ending=%q", ending), func(t *testing.T) {
			data := "{\"run_id\":0}\n{\"run_id\":1}\nbad\n{\"run_id\":2}\n{\"partial\":" + ending
			writeFactorMiningTestFile(t, dir, "runs.jsonl", data)
			body := factorMiningTestGet(t, r, "/api/factor-mining/runs?limit=3")
			assertFactorMiningJSON(t, body["runs"], `[{"run_id":2}]`)
			body = factorMiningTestGet(t, r, "/api/factor-mining/runs?limit=500")
			assertFactorMiningJSON(t, body["runs"], `[{"run_id":2},{"run_id":1},{"run_id":0}]`)
		})
	}
	// Valid records larger than bufio.Scanner's default token limit survive.
	largeRun := `{"future":"` + strings.Repeat("x", 70<<10) + `","run_id":9007199254740993}`
	writeFactorMiningTestFile(t, dir, "runs.jsonl", largeRun+"\n")
	body := factorMiningTestGet(t, r, "/api/factor-mining/runs")
	assertFactorMiningJSON(t, body["runs"], "["+largeRun+"]")
}

func TestFactorMiningRunsUnavailable(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("FACTOR_MINING_DIR", dir)
	r := factorMiningTestRouter()
	for _, data := range []string{"missing", "", "bad\n{", "\n\r\n"} {
		t.Run(data, func(t *testing.T) {
			if data != "missing" {
				writeFactorMiningTestFile(t, dir, "runs.jsonl", data)
			}
			body := factorMiningTestGet(t, r, "/api/factor-mining/runs")
			assertFactorMiningJSON(t, body["runs"], `[]`)
		})
	}
}

func TestFactorMiningFileSizeLimit(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("FACTOR_MINING_DIR", dir)
	r := factorMiningTestRouter()
	// The oversized payload is valid JSON, so only the size check can reject it.
	oversized := `"` + strings.Repeat("x", factorMiningMaxFileSize-1) + `"`
	writeFactorMiningTestFile(t, dir, "status.json", oversized)
	writeFactorMiningTestFile(t, dir, "crypto/ensemble.json", oversized)
	writeFactorMiningTestFile(t, dir, "runs.jsonl", oversized)
	body := factorMiningTestGet(t, r, "/api/factor-mining/overview")
	assertFactorMiningJSON(t, body["status"], `null`)
	assertFactorMiningJSON(t, body["zoo"], `{"crypto":null,"us":null,"hk":null}`)
	assertFactorMiningJSON(t, body["ensemble"], `{"crypto":null,"us":null,"hk":null}`)
	body = factorMiningTestGet(t, r, "/api/factor-mining/runs")
	assertFactorMiningJSON(t, body["runs"], `[]`)
	// Exactly 8 MiB is allowed.
	atLimit := `"` + strings.Repeat("x", factorMiningMaxFileSize-2) + `"`
	writeFactorMiningTestFile(t, dir, "status.json", atLimit)
	body = factorMiningTestGet(t, r, "/api/factor-mining/overview")
	if len(body["status"]) != factorMiningMaxFileSize {
		t.Fatalf("8 MiB JSON was not preserved: got %d bytes", len(body["status"]))
	}
}

func TestFactorMiningDirectoryAndFixedPaths(t *testing.T) {
	t.Chdir(t.TempDir())
	t.Setenv("FACTOR_MINING_DIR", "")
	writeFactorMiningTestFile(t, "data/factor_mining", "status.json", `{"directory":"default"}`)
	writeFactorMiningTestFile(t, "data/factor_mining", "runs.jsonl", `{"run_id":"default"}`)
	r := factorMiningTestRouter()
	body := factorMiningTestGet(t, r, "/api/factor-mining/overview")
	assertFactorMiningJSON(t, body["status"], `{"directory":"default"}`)
	body = factorMiningTestGet(t, r, "/api/factor-mining/runs")
	assertFactorMiningJSON(t, body["runs"], `[{"run_id":"default"}]`)
	dir := t.TempDir()
	t.Setenv("FACTOR_MINING_DIR", dir)
	writeFactorMiningTestFile(t, dir, "status.json", `{"directory":"override"}`)
	writeFactorMiningTestFile(t, dir, "runs.jsonl", `{"run_id":"override"}`)
	query := "?path=../../status.json&dir=../../&market=../../&file=../../status.json"
	body = factorMiningTestGet(t, r, "/api/factor-mining/overview"+query)
	assertFactorMiningJSON(t, body["status"], `{"directory":"override"}`)
	body = factorMiningTestGet(t, r, "/api/factor-mining/runs"+query)
	assertFactorMiningJSON(t, body["runs"], `[{"run_id":"override"}]`)
}

func TestFactorMiningRoutesRequireLogin(t *testing.T) {
	t.Setenv("FACTOR_MINING_DIR", t.TempDir())
	srv, _, token, _, _ := idorFixture(t)
	// Use the actual server registration so moving either route out of the
	// protected group would fail this test.
	oldRegistry := append([]RouteDoc(nil), routeRegistry...)
	t.Cleanup(func() { routeRegistry = oldRegistry })
	srv.router = gin.New()
	srv.cryptoHandler = NewCryptoHandler(nil)
	srv.setupRoutes()
	cases := []struct {
		method string
		path   string
		body   string
	}{
		{http.MethodGet, "/api/factor-mining/overview", ""},
		{http.MethodGet, "/api/factor-mining/runs", ""},
		{http.MethodGet, "/api/factor-mining/llm-config", ""},
		{http.MethodPut, "/api/factor-mining/llm-config", `{"enabled":false,"provider":"openai","model_id":""}`},
	}
	for _, tc := range cases {
		for _, header := range []string{"", "invalid", "Bearer invalid", "Bearer " + token} {
			var bodyReader *bytes.Reader
			if tc.body != "" {
				bodyReader = bytes.NewReader([]byte(tc.body))
			} else {
				bodyReader = bytes.NewReader(nil)
			}
			req := httptest.NewRequest(tc.method, tc.path, bodyReader)
			if tc.body != "" {
				req.Header.Set("Content-Type", "application/json")
			}
			if header != "" {
				req.Header.Set("Authorization", header)
			}
			rec := httptest.NewRecorder()
			srv.router.ServeHTTP(rec, req)
			want := http.StatusUnauthorized
			if header == "Bearer "+token {
				want = http.StatusOK
			}
			if rec.Code != want {
				t.Fatalf("%s %s: got %d, want %d: %s", tc.method, tc.path, rec.Code, want, rec.Body.String())
			}
		}
	}
}

func setupFactorMiningAuthRouter(t *testing.T) (*Server, string, string) {
	t.Helper()
	privPEM, _, err := crypto.GenerateKeyPair()
	if err != nil {
		t.Fatal(err)
	}
	dataKey, err := crypto.GenerateDataKey()
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv(crypto.EnvRSAPrivateKey, privPEM)
	t.Setenv(crypto.EnvDataEncryptionKey, dataKey)
	cs, err := crypto.NewCryptoService()
	if err != nil {
		t.Fatal(err)
	}
	crypto.SetGlobalCryptoService(cs)
	t.Cleanup(func() { crypto.SetGlobalCryptoService(nil) })

	srv, _, tokenA, userA, _ := idorFixture(t)
	oldRegistry := append([]RouteDoc(nil), routeRegistry...)
	t.Cleanup(func() { routeRegistry = oldRegistry })
	srv.router = gin.New()
	srv.cryptoHandler = NewCryptoHandler(cs)
	srv.setupRoutes()
	return srv, tokenA, userA
}

func TestFactorMiningLLMConfigDefaultsAndSafeModels(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "nested")
	t.Setenv("FACTOR_MINING_DIR", dir)
	srv, tokenA, userA := setupFactorMiningAuthRouter(t)

	if err := srv.store.AIModel().Create(userA, "model-a-ok", "DeepSeek Pro", "deepseek", true, "sk-secret-aaa", "https://api.deepseek.com"); err != nil {
		t.Fatal(err)
	}
	if err := srv.store.AIModel().Update(userA, "model-a-ok", true, "", "https://api.deepseek.com", "deepseek-chat"); err != nil {
		t.Fatal(err)
	}
	if err := srv.store.AIModel().Create(userA, "model-a-nokey", "OpenAI Empty", "openai", true, "   ", ""); err != nil {
		t.Fatal(err)
	}
	if err := srv.store.AIModel().Create("user-bbb", "model-b-secret", "Claude B", "claude", true, "sk-secret-bbb", ""); err != nil {
		t.Fatal(err)
	}

	req := httptest.NewRequest(http.MethodGet, "/api/factor-mining/llm-config", nil)
	req.Header.Set("Authorization", "Bearer "+tokenA)
	rec := httptest.NewRecorder()
	srv.router.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("GET llm-config: %d %s", rec.Code, rec.Body.String())
	}

	raw := rec.Body.String()
	for _, forbidden := range []string{`"api_key"`, `"apiKey"`, "sk-secret-aaa", "sk-secret-bbb", "model-b-secret"} {
		if strings.Contains(raw, forbidden) {
			t.Fatalf("GET llm-config leaked %q in body: %s", forbidden, raw)
		}
	}

	if _, err := os.Stat(filepath.Join(dir, "llm_config.json")); !os.IsNotExist(err) {
		t.Fatalf("GET llm-config should not create file, stat err=%v", err)
	}

	var resp map[string]json.RawMessage
	if err := json.Unmarshal(rec.Body.Bytes(), &resp); err != nil {
		t.Fatal(err)
	}
	assertFactorMiningJSON(t, resp["config"], `{"enabled":true,"provider":"openai","model_id":"","model_name":"","custom_model_name":"","updated_at":null}`)
	assertFactorMiningJSON(t, resp["models"], `[
		{"id":"model-a-nokey","name":"OpenAI Empty","provider":"openai","enabled":true,"custom_model_name":"","custom_api_url":"","has_api_key":false},
		{"id":"model-a-ok","name":"DeepSeek Pro","provider":"deepseek","enabled":true,"custom_model_name":"deepseek-chat","custom_api_url":"https://api.deepseek.com","has_api_key":true}
	]`)
}

func TestFactorMiningLLMConfigCorruptFile(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("FACTOR_MINING_DIR", dir)
	var logs bytes.Buffer
	oldOutput := logger.Log.Out
	logger.Log.SetOutput(&logs)
	t.Cleanup(func() { logger.Log.SetOutput(oldOutput) })

	for _, bad := range []string{`{"enabled":`, `null`, `[]`, ``} {
		logs.Reset()
		writeFactorMiningTestFile(t, dir, "llm_config.json", bad)
		body := factorMiningTestGet(t, factorMiningTestRouter(), "/api/factor-mining/llm-config")
		assertFactorMiningJSON(t, body["config"], `{"enabled":true,"provider":"openai","model_id":"","model_name":"","custom_model_name":"","updated_at":null}`)
		assertFactorMiningJSON(t, body["errors"], `{"llm_config":"invalid_or_unreadable"}`)
		assertFactorMiningJSON(t, body["models"], `[]`)
		if !strings.Contains(logs.String(), "Invalid JSON in") {
			t.Fatalf("expected warning log for %q, got: %s", bad, logs.String())
		}
	}
}

func TestFactorMiningLLMConfigPutValidationAndIDOR(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "fm")
	t.Setenv("FACTOR_MINING_DIR", dir)
	srv, tokenA, userA := setupFactorMiningAuthRouter(t)

	if err := srv.store.AIModel().Create(userA, "model-a-ok", "DeepSeek Pro", "deepseek", true, "sk-a-ok", "https://api.deepseek.com"); err != nil {
		t.Fatal(err)
	}
	if err := srv.store.AIModel().Update(userA, "model-a-ok", true, "", "https://api.deepseek.com", "deepseek-reasoner"); err != nil {
		t.Fatal(err)
	}
	if err := srv.store.AIModel().Create(userA, "model-a-disabled", "Disabled Model", "openai", false, "sk-a-dis", ""); err != nil {
		t.Fatal(err)
	}
	if err := srv.store.AIModel().Create(userA, "model-a-nokey", "NoKey Model", "qwen", true, "", ""); err != nil {
		t.Fatal(err)
	}
	if err := srv.store.AIModel().Create("user-bbb", "model-b-ok", "Foreign Model", "claude", true, "sk-b-ok", ""); err != nil {
		t.Fatal(err)
	}
	if err := srv.store.AIModel().Create("default", "model-default-ok", "Default Tenant Model", "openai", true, "sk-def-ok", ""); err != nil {
		t.Fatal(err)
	}

	doPut := func(payload string) *httptest.ResponseRecorder {
		req := httptest.NewRequest(http.MethodPut, "/api/factor-mining/llm-config", strings.NewReader(payload))
		req.Header.Set("Authorization", "Bearer "+tokenA)
		req.Header.Set("Content-Type", "application/json")
		rec := httptest.NewRecorder()
		srv.router.ServeHTTP(rec, req)
		return rec
	}

	// Cross-user IDOR and "default" tenant model must be rejected without creating file.
	for _, foreignID := range []string{"model-b-ok", "model-default-ok", "nonexistent"} {
		rec := doPut(fmt.Sprintf(`{"enabled":true,"provider":"","model_id":%q}`, foreignID))
		if rec.Code != http.StatusNotFound && rec.Code != http.StatusBadRequest {
			t.Fatalf("PUT foreign/missing model %s: got %d, want 404/400: %s", foreignID, rec.Code, rec.Body.String())
		}
	}
	if _, err := os.Stat(filepath.Join(dir, "llm_config.json")); !os.IsNotExist(err) {
		t.Fatalf("rejected PUTs should not create llm_config.json")
	}

	// Disabled or missing-key model must be rejected with 400 when enabled.
	for _, invalidModel := range []string{"model-a-disabled", "model-a-nokey"} {
		rec := doPut(fmt.Sprintf(`{"enabled":true,"provider":"","model_id":%q}`, invalidModel))
		if rec.Code != http.StatusBadRequest {
			t.Fatalf("PUT %s: got %d, want 400: %s", invalidModel, rec.Code, rec.Body.String())
		}
		if !strings.Contains(strings.ToLower(rec.Body.String()), "selected ai model must be enabled with an api key") {
			t.Fatalf("PUT %s unexpected message: %s", invalidModel, rec.Body.String())
		}
	}

	// Missing both model_id and provider when enabled, or non-whitelisted provider.
	for _, badBody := range []string{
		`{"enabled":true,"provider":"","model_id":""}`,
		`{"enabled":true,"provider":"../evil","model_id":""}`,
		`{"enabled":true,"provider":"OPENAI","model_id":""}`,
		`{"enabled":false,"provider":"bad provider","model_id":""}`,
		`{"enabled":true,"provider":"` + strings.Repeat("a", 33) + `","model_id":""}`,
	} {
		rec := doPut(badBody)
		if rec.Code != http.StatusBadRequest {
			t.Fatalf("PUT %s: got %d, want 400: %s", badBody, rec.Code, rec.Body.String())
		}
	}

	// Valid PUT with owned enabled model persists atomically and populates metadata.
	rec := doPut(`{"enabled":true,"provider":"ignored","model_id":"model-a-ok"}`)
	if rec.Code != http.StatusOK {
		t.Fatalf("PUT valid model: %d %s", rec.Code, rec.Body.String())
	}
	if strings.Contains(rec.Body.String(), "sk-a-ok") || strings.Contains(rec.Body.String(), `"api_key"`) || strings.Contains(rec.Body.String(), `"apiKey"`) {
		t.Fatalf("PUT response leaked secret: %s", rec.Body.String())
	}

	var putResp struct {
		Config factorMiningLLMConfig  `json:"config"`
		Models []factorMiningLLMModel `json:"models"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &putResp); err != nil {
		t.Fatal(err)
	}
	if !putResp.Config.Enabled || putResp.Config.Provider != "deepseek" || putResp.Config.ModelID != "model-a-ok" ||
		putResp.Config.ModelName != "DeepSeek Pro" || putResp.Config.CustomModelName != "deepseek-reasoner" {
		t.Fatalf("unexpected saved config: %+v", putResp.Config)
	}
	if putResp.Config.UpdatedAt == nil {
		t.Fatalf("expected updated_at to be set")
	}
	if _, err := time.Parse(time.RFC3339, *putResp.Config.UpdatedAt); err != nil {
		t.Fatalf("updated_at not RFC3339 (%q): %v", *putResp.Config.UpdatedAt, err)
	}
	if len(putResp.Models) != 3 {
		t.Fatalf("expected 3 models for userA, got %d", len(putResp.Models))
	}

	// Verify atomic file persistence & no leftover temp files.
	entries, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	if len(entries) != 1 || entries[0].Name() != "llm_config.json" {
		t.Fatalf("expected only llm_config.json in %s, got %d entries", dir, len(entries))
	}

	// Subsequent GET reads persisted config.
	getReq := httptest.NewRequest(http.MethodGet, "/api/factor-mining/llm-config", nil)
	getReq.Header.Set("Authorization", "Bearer "+tokenA)
	getRec := httptest.NewRecorder()
	srv.router.ServeHTTP(getRec, getReq)
	if getRec.Code != http.StatusOK {
		t.Fatalf("GET after PUT: %d %s", getRec.Code, getRec.Body.String())
	}
	var getResp struct {
		Config factorMiningLLMConfig `json:"config"`
	}
	if err := json.Unmarshal(getRec.Body.Bytes(), &getResp); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(getResp.Config, putResp.Config) {
		t.Fatalf("GET config %+v != PUT config %+v", getResp.Config, putResp.Config)
	}

	// Valid PUT disabling LLM mining with empty model_id and whitelisted provider.
	rec = doPut(`{"enabled":false,"provider":"openai","model_id":""}`)
	if rec.Code != http.StatusOK {
		t.Fatalf("PUT disable: %d %s", rec.Code, rec.Body.String())
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &putResp); err != nil {
		t.Fatal(err)
	}
	if putResp.Config.Enabled || putResp.Config.Provider != "openai" || putResp.Config.ModelID != "" {
		t.Fatalf("unexpected disabled config: %+v", putResp.Config)
	}
}
