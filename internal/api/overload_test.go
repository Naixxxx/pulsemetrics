package api_test

import (
	"context"
	"errors"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"pulsemetrics/internal/analytics"
	"pulsemetrics/internal/api"
)

type blockedStore struct {
	started chan struct{}
}

func (*blockedStore) Ping(context.Context) error { return errors.New("offline") }

func (*blockedStore) Read(context.Context, int, bool) ([]byte, string, error) {
	return nil, "error", errors.New("offline")
}

func (s *blockedStore) Append(ctx context.Context, _ int, _ analytics.Point) (analytics.Report, error) {
	close(s.started)
	<-ctx.Done()

	return analytics.Report{}, ctx.Err()
}

func TestDependencyFailure(t *testing.T) {
	db := &blockedStore{started: make(chan struct{})}
	h := api.New(t.Context(), db, 1)

	call(t, h, "GET", "/healthz", "", 204)
	call(t, h, "GET", "/readyz", "", 503)
	call(t, h, "GET", "/analyze", "", 503)

	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()

	done := make(chan int, 1)

	go func() {
		w := httptest.NewRecorder()
		r := httptest.NewRequestWithContext(ctx, "POST", "/metrics", strings.NewReader(sample))
		h.ServeHTTP(w, r)
		done <- w.Code
	}()

	select {
	case <-db.started:
		cancel()
	case <-time.After(time.Second):
		t.Fatal("request did not reach worker")
	}

	select {
	case status := <-done:
		if status != 504 && status != 503 {
			t.Fatalf("cancelled request returned %d", status)
		}
	case <-time.After(time.Second):
		t.Fatal("request did not stop after cancellation")
	}
}
