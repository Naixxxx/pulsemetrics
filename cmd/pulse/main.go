package main

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"net/http/pprof"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"

	"github.com/redis/go-redis/v9"
	"pulsemetrics/internal/api"
	"pulsemetrics/internal/storage"
)

func env(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}

	return fallback
}

func main() {
	if err := run(); err != nil {
		slog.Error("service stopped", "error", err)
		os.Exit(1)
	}
}

func run() error {
	n, err := strconv.Atoi(env("WORKERS", "12"))
	if err != nil || n < 1 || n > 256 {
		return fmt.Errorf("WORKERS must be 1..256")
	}

	db := redis.NewClient(&redis.Options{
		Addr: env("REDIS_ADDR", "127.0.0.1:6379"), Password: os.Getenv("REDIS_PASSWORD"),
		MaxRetries: -1, DialTimeout: time.Second, ReadTimeout: time.Second, WriteTimeout: time.Second,
		ContextTimeoutEnabled: true,
	})
	defer db.Close()

	signalCtx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	workers, cancel := context.WithCancel(context.Background())
	defer cancel()

	handler := api.New(workers, storage.Store{DB: db, Prefix: "pulse"}, n)

	srv := http.Server{Addr: env("HTTP_ADDR", "127.0.0.1:8080"), Handler: handler,
		ReadHeaderTimeout: 2 * time.Second, ReadTimeout: 5 * time.Second, WriteTimeout: 8 * time.Second, IdleTimeout: 60 * time.Second}

	if os.Getenv("PPROF") == "1" {
		mux := http.NewServeMux()
		mux.HandleFunc("/debug/pprof/", pprof.Index)
		mux.HandleFunc("/debug/pprof/profile", pprof.Profile)

		debug := http.Server{Addr: "127.0.0.1:6060", Handler: mux, ReadHeaderTimeout: 2 * time.Second}
		defer debug.Close()

		go func() {
			if e := debug.ListenAndServe(); e != nil && !errors.Is(e, http.ErrServerClosed) {
				slog.Warn("pprof", "error", e)
			}
		}()
	}

	done := make(chan error, 1)

	go func() { done <- srv.ListenAndServe() }()

	slog.Info("starting pulsemetrics", "address", srv.Addr, "workers", n)

	select {
	case err := <-done:
		return err
	case <-signalCtx.Done():
		ctx, finish := context.WithTimeout(context.Background(), 10*time.Second)
		defer finish()
		return srv.Shutdown(ctx)
	}
}
