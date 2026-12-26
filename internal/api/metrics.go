package api

import (
	"net/http"
	"strconv"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/collectors"
	"github.com/prometheus/client_golang/prometheus/promauto"
	"github.com/prometheus/client_golang/prometheus/promhttp"
)

type metrics struct {
	requests, cache                 *prometheus.CounterVec
	duration                        *prometheus.HistogramVec
	processed, evaluated, anomalies prometheus.Counter
	forecast, observed              *prometheus.GaugeVec
}

func (s *server) monitoring() http.Handler {
	reg := prometheus.NewRegistry()

	reg.MustRegister(collectors.NewGoCollector(), collectors.NewProcessCollector(collectors.ProcessCollectorOpts{}))

	f := promauto.With(reg)

	s.requests = f.NewCounterVec(prometheus.CounterOpts{Name: "pulse_http_requests_total", Help: "Completed API requests."}, []string{"route", "status"})

	s.duration = f.NewHistogramVec(prometheus.HistogramOpts{Name: "pulse_http_duration_seconds", Help: "API processing time including Redis.",
		Buckets: []float64{.0001, .00025, .0005, .001, .002, .005, .01, .025, .05, .1, .25, .5, 1, 2}}, []string{"route"})

	s.cache = f.NewCounterVec(prometheus.CounterOpts{Name: "pulse_cache_total", Help: "Report cache outcomes."}, []string{"outcome"})

	s.processed = f.NewCounter(prometheus.CounterOpts{Name: "pulse_events_total", Help: "Events processed including warm-up."})

	s.evaluated = f.NewCounter(prometheus.CounterOpts{Name: "pulse_evaluated_total", Help: "Events evaluated on a full window."})

	s.anomalies = f.NewCounter(prometheus.CounterOpts{Name: "pulse_anomalies_total", Help: "Events outside two standard deviations on either metric."})

	s.forecast = f.NewGaugeVec(prometheus.GaugeOpts{Name: "pulse_forecast", Help: "Last forecast for reference source 0 on this replica."}, []string{"signal"})

	s.observed = f.NewGaugeVec(prometheus.GaugeOpts{Name: "pulse_observed", Help: "Last observation for reference source 0 on this replica."}, []string{"signal"})

	f.NewGaugeFunc(prometheus.GaugeOpts{Name: "pulse_queue_depth", Help: "Events waiting for a worker."}, func() float64 { return float64(len(s.queue)) })
	return promhttp.HandlerFor(reg, promhttp.HandlerOpts{})
}

type endpoint func(http.ResponseWriter, *http.Request, int) (int, []byte)

func (s *server) measure(route string, fn endpoint) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()

		source, err := strconv.Atoi(r.URL.Query().Get("source"))

		if !r.URL.Query().Has("source") {
			source, err = 0, nil
		}

		status, body := 400, []byte(`{"error":"source must be 0..255"}`)

		if err == nil && source >= 0 && source <= 255 {
			status, body = fn(w, r, source)
		}

		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(status)
		_, _ = w.Write(body)

		s.duration.WithLabelValues(route).Observe(time.Since(start).Seconds())
		s.requests.WithLabelValues(route, strconv.Itoa(status)).Inc()
	}
}
