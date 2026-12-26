package api

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"time"

	"pulsemetrics/internal/analytics"
	"pulsemetrics/internal/storage"
)

type Repository interface {
	Ping(context.Context) error
	Append(context.Context, int, analytics.Point) (analytics.Report, error)
	Read(context.Context, int, bool) ([]byte, string, error)
}

type work struct {
	ctx    context.Context
	source int
	point  analytics.Point
	reply  chan []byte
}

type server struct {
	metrics
	store Repository
	queue chan work
}

func New(ctx context.Context, store Repository, workers int) http.Handler {
	s := &server{store: store, queue: make(chan work, workers*16)}

	mux := http.NewServeMux()
	mux.Handle("GET /metrics", s.monitoring())
	mux.HandleFunc("POST /metrics", s.measure("ingest", s.ingest))
	mux.HandleFunc("GET /analyze", s.measure("analyze", s.analyze))
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(204) })
	mux.HandleFunc("GET /readyz", func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), time.Second)

		defer cancel()

		if store.Ping(ctx) != nil {
			w.WriteHeader(503)
			return
		}

		w.WriteHeader(204)
	})

	for range workers {
		go s.worker(ctx)
	}

	return mux
}

func (s *server) worker(ctx context.Context) {
	for {
		select {
		case <-ctx.Done():
			return
		case j := <-s.queue:
			if j.ctx.Err() != nil {
				continue
			}

			report, err := s.store.Append(j.ctx, j.source, j.point)

			if err != nil {
				j.reply <- nil
				continue
			}

			s.processed.Inc()

			if report.Ready {
				s.evaluated.Inc()

				if report.Anomaly {
					s.anomalies.Inc()
				}

				if j.source == 0 {
					s.forecast.WithLabelValues("cpu").Set(report.CPU.Forecast)
					s.forecast.WithLabelValues("rps").Set(report.RPS.Forecast)
					s.observed.WithLabelValues("cpu").Set(report.Latest.CPU)
					s.observed.WithLabelValues("rps").Set(report.Latest.RPS)
				}
			}

			b, err := json.Marshal(report)
			if err != nil {
				j.reply <- nil
				continue
			}

			j.reply <- b
		}
	}
}

func (s *server) ingest(w http.ResponseWriter, r *http.Request, source int) (int, []byte) {
	var input struct {
		Timestamp time.Time `json:"timestamp"`
		CPU       *float64  `json:"cpu"`
		RPS       *float64  `json:"rps"`
	}

	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4096))
	dec.DisallowUnknownFields()

	if dec.Decode(&input) != nil || dec.Decode(new(any)) != io.EOF ||
		input.Timestamp.IsZero() || input.CPU == nil || *input.CPU < 0 || *input.CPU > 100 ||

		input.RPS == nil || *input.RPS < 0 || *input.RPS > 1e9 {

		return 400, []byte(`{"error":"expected RFC3339 timestamp, cpu 0..100 and rps 0..1e9"}`)
	}

	ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
	defer cancel()

	job := work{ctx, source, analytics.Point{Timestamp: input.Timestamp.UTC(), CPU: *input.CPU, RPS: *input.RPS}, make(chan []byte, 1)}
	select {
	case s.queue <- job:
	default:
		return 503, []byte(`{"error":"queue full"}`)
	}

	select {
	case b := <-job.reply:
		if b == nil {
			return 503, []byte(`{"error":"processing failed"}`)
		}
		return 200, b
	case <-ctx.Done():
		return 504, []byte(`{"error":"processing timeout"}`)
	}
}

func (s *server) analyze(_ http.ResponseWriter, r *http.Request, source int) (int, []byte) {
	mode := r.URL.Query().Get("cache")

	if mode != "" && mode != "on" && mode != "off" {
		return 400, []byte(`{"error":"cache must be on or off"}`)
	}

	b, outcome, err := s.store.Read(r.Context(), source, mode == "off")

	s.cache.WithLabelValues(outcome).Inc()

	if errors.Is(err, storage.ErrEmpty) {
		return 404, []byte(`{"error":"no samples"}`)
	}

	if err != nil {
		return 503, []byte(`{"error":"cannot read report"}`)
	}

	return 200, b
}
