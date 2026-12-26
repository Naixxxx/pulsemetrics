package api_test

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/redis/go-redis/v9"
	"pulsemetrics/internal/analytics"
	"pulsemetrics/internal/api"
	"pulsemetrics/internal/storage"
)

func database(t *testing.T) storage.Store {
	t.Helper()

	if _, err := exec.LookPath("redis-server"); err != nil {
		if os.Getenv("REQUIRE_REDIS") == "1" {
			t.Fatal(err)
		}
		t.Skip("redis-server unavailable; run nix-shell --run 'make test'")
	}

	dir := t.TempDir()

	sock := filepath.Join(dir, "db.sock")

	cmd := exec.Command("redis-server", "--port", "0", "--unixsocket", sock, "--save", "", "--dir", dir)
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}

	t.Cleanup(func() { _ = cmd.Process.Kill(); _ = cmd.Wait() })

	db := redis.NewClient(&redis.Options{Network: "unix", Addr: sock, MaxRetries: -1})

	t.Cleanup(func() { _ = db.Close() })

	ctx, cancel := context.WithTimeout(t.Context(), 3*time.Second)
	defer cancel()

	for db.Ping(ctx).Err() != nil {
		if ctx.Err() != nil {
			t.Fatal("redis startup timeout")
		}

		time.Sleep(10 * time.Millisecond)
	}

	return storage.Store{DB: db, Prefix: "test"}
}

func call(t *testing.T, h http.Handler, method, path, body string, status int) []byte {
	t.Helper()

	w := httptest.NewRecorder()

	h.ServeHTTP(w, httptest.NewRequest(method, path, strings.NewReader(body)))

	if w.Code != status {
		t.Errorf("%s %s: got %d: %s", method, path, w.Code, w.Body)
	}

	return w.Body.Bytes()
}

const sample = `{"timestamp":"2026-01-01T00:00:00Z","cpu":50,"rps":800}`

func TestReplicas(t *testing.T) {
	db := database(t)

	a, b := api.New(t.Context(), db, 8), api.New(t.Context(), db, 8)

	call(t, a, "GET", "/readyz", "", 204)
	call(t, a, "GET", "/analyze", "", 404)

	for _, body := range []string{"{}", sample + sample, strings.Replace(sample, "800", "null", 1), strings.Replace(sample, "800", "-1", 1), strings.Replace(sample, "50", "101", 1)} {
		call(t, a, "POST", "/metrics", body, 400)
	}

	call(t, a, "POST", "/metrics?source=256", sample, 400)

	versions := make([]int, 80)

	var wg sync.WaitGroup

	for i := range versions {
		wg.Go(func() {
			h := []http.Handler{a, b}[i%2]

			raw := call(t, h, "POST", "/metrics", sample, 200)

			var r analytics.Report

			if err := json.Unmarshal(raw, &r); err != nil {
				t.Error(err)
				return
			}

			versions[i] = int(r.Version)
			if r.History != min(int(r.Version)-1, 50) || r.Ready != (r.Version > 50) || r.Anomaly {
				t.Errorf("%+v", r)
			}
		})
	}

	wg.Wait()

	slices.Sort(versions)

	for i, v := range versions {
		if v != i+1 {
			t.Fatalf("missing or duplicate version: %v", versions)
		}
	}

	first := call(t, a, "GET", "/analyze", "", 200)
	if !bytes.Equal(first, call(t, b, "GET", "/analyze", "", 200)) {
		t.Fatal("cache mismatch")
	}

	spike := call(t, b, "POST", "/metrics", strings.Replace(sample, "800", "1800", 1), 200)

	for _, url := range []string{"/analyze", "/analyze?cache=off"} {
		if !bytes.Equal(spike, call(t, a, "GET", url, "", 200)) {
			t.Fatal("stale report")
		}
	}

	call(t, b, "GET", "/analyze?source=1", "", 404)

	scrape := string(call(t, b, "GET", "/metrics", "", 200))

	for _, key := range []string{"pulse_anomalies_total", `pulse_cache_total{outcome="hit"}`} {
		if !strings.Contains(scrape, fmt.Sprintf("%s 1\n", key)) {
			t.Errorf("missing %s", key)
		}
	}
}
