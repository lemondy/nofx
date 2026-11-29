package api

import (
	"database/sql"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
	"nofx/store"
)

func TestFQLongShadowOwnerAndProjection(t *testing.T) {
	srv, _, token, user, trader := idorFixture(t)
	dir := t.TempDir()
	t.Chdir(dir)
	oldRegistry := append([]RouteDoc(nil), routeRegistry...)
	t.Cleanup(func() { routeRegistry = oldRegistry })
	srv.router = gin.New()
	srv.cryptoHandler = NewCryptoHandler(nil)
	srv.setupRoutes()
	get := func(id, bearer string, status int) map[string]any {
		t.Helper()
		req := httptest.NewRequest("GET", "/api/traders/"+id+"/long-shadow", nil)
		if bearer != "" {
			req.Header.Set("Authorization", "Bearer "+bearer)
		}
		rec := httptest.NewRecorder()
		srv.router.ServeHTTP(rec, req)
		if rec.Code != status {
			t.Fatalf("status %d != %d: %s", rec.Code, status, rec.Body.String())
		}
		if strings.Contains(rec.Body.String(), "PRIVATE") {
			t.Fatalf("unprojected response: %s", rec.Body.String())
		}
		var body map[string]any
		if err := json.Unmarshal(rec.Body.Bytes(), &body); err != nil {
			t.Fatal(err)
		}
		return body
	}
	empty := func(body map[string]any) {
		t.Helper()
		if body["available"] != false || len(body["signals"].([]any)) != 0 {
			t.Fatalf("expected unavailable: %#v", body)
		}
	}
	get(trader, "", http.StatusUnauthorized)
	get("trader-B", token, http.StatusNotFound)
	empty(get(trader, token, http.StatusOK))
	path := filepath.Join("data", "research", "fq_long_shadow.sqlite")
	if _, err := os.Stat(path); !os.IsNotExist(err) {
		t.Fatalf("missing report was created: %v", err)
	}
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	if _, err = db.Exec("CREATE TABLE signals(trader TEXT,as_of TEXT,state TEXT,payload TEXT,PRIMARY KEY(trader,as_of))"); err != nil {
		t.Fatal(err)
	}
	seed := func(id, date, payload string) {
		t.Helper()
		if _, err = db.Exec("INSERT INTO signals VALUES (?,?,?,?)", id, date, "open", payload); err != nil {
			t.Fatal(err)
		}
	}
	seed("trader-B", "2026-11-28", `{"as_of":"PRIVATE","seats":[]}`)
	if err := srv.store.Trader().Create(&store.Trader{ID: "other-owned", UserID: user, Name: "Other"}); err != nil {
		t.Fatal(err)
	}
	seed(trader, "2026-11-28", `{"as_of":"2026-11-28","run_id":"a","published_at":9.5,"due_at":20.5,"status":"open","seats":[{"original":"AAA","alternate":null,"replace":false,"budget_usdt":6,"legs":{"original":{"entry":{"status":"blocked","reason":"minimum_notional","qty":0,"debug":"PRIVATE"}}}}],"evidence":{"secret":"PRIVATE"},"account":{"secret":"PRIVATE"}}`)
	seed(trader, "2026-11-27", `{"as_of":"2026-11-27","run_id":"b","published_at":1,"due_at":10,"status":"closed","seats":[{"original":"BBB","alternate":"CCC","replace":true,"budget_usdt":6,"original_net_usdt":0,"alternate_net_usdt":0,"policy_delta_usdt":0,"legs":{"debug":{"reason":"PRIVATE"}}}]}`)
	empty(get("other-owned", token, http.StatusOK))
	body := get(trader, token, http.StatusOK)
	rows := body["signals"].([]any)
	if body["available"] != true || len(rows) != 2 {
		t.Fatalf("wrong rows: %#v", body)
	}
	first := rows[0].(map[string]any)
	if first["as_of"] != "2026-11-28" || first["published_at"] != 9.5 {
		t.Fatalf("wrong first signal: %#v", first)
	}
	seat := first["seats"].([]any)[0].(map[string]any)
	if seat["alternate"] != nil || seat["policy_delta_usdt"] != nil {
		t.Fatalf("spurious result: %#v", seat)
	}
	quote := seat["legs"].(map[string]any)["original"].(map[string]any)["entry"].(map[string]any)
	if quote["qty"] != float64(0) || quote["reason"] != "minimum_notional" {
		t.Fatalf("lost zero quote: %#v", quote)
	}
	closed := rows[1].(map[string]any)["seats"].([]any)[0].(map[string]any)
	if closed["policy_delta_usdt"] != float64(0) || closed["alternate_net_usdt"] != float64(0) {
		t.Fatalf("lost zero: %#v", closed)
	}
	t.Run("funding retry preserves independently settled legs", func(t *testing.T) {
		// settle() records the blocked original's zero before the alternate's
		// funding lookup fails. Seat totals appear only after the retry succeeds.
		seed(trader, "2026-11-29", `{
			"as_of":"2026-11-29","status":"open","seats":[{
				"original":"AAA","alternate":"BBB","replace":true,"budget_usdt":6,
				"entry_state":"observed","exit_state":"observed","error":"funding unavailable",
				"legs":{"original":{"entry":{"status":"blocked","qty":0},"net_usdt":0},
					"alternate":{"entry":{"status":"filled","qty":1},"exit":{"status":"filled","qty":1}}}
			}]}`)
		latestSeat := func() map[string]any {
			return get(trader, token, http.StatusOK)["signals"].([]any)[0].(map[string]any)["seats"].([]any)[0].(map[string]any)
		}
		partial := latestSeat()
		if partial["original_net_usdt"] != float64(0) || partial["alternate_net_usdt"] != nil || partial["policy_delta_usdt"] != nil {
			t.Fatalf("incorrect partially settled seat: %#v", partial)
		}
		if _, exposed := partial["legs"].(map[string]any)["original"].(map[string]any)["net_usdt"]; exposed {
			t.Fatal("leg result must be projected at seat level only")
		}
		_, err := db.Exec(`UPDATE signals SET state='closed', payload=json_set(payload,
			'$.status','closed', '$.seats[0].legs.alternate.net_usdt',-0.12,
			'$.seats[0].original_net_usdt',0,'$.seats[0].alternate_net_usdt',-0.12,
			'$.seats[0].policy_delta_usdt',-0.12)
			WHERE trader=? AND as_of='2026-11-29'`, trader)
		if err != nil {
			t.Fatal(err)
		}
		settled := latestSeat()
		if settled["original_net_usdt"] != float64(0) || settled["alternate_net_usdt"] != -0.12 || settled["policy_delta_usdt"] != -0.12 {
			t.Fatalf("incorrect settled seat: %#v", settled)
		}
	})

}
