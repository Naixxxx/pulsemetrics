package storage

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"

	"github.com/redis/go-redis/v9"
	"pulsemetrics/internal/analytics"
)

var ErrEmpty = errors.New("no observations")

type Store struct {
	DB     *redis.Client
	Prefix string
}

func (s Store) keys(source int) (string, string, string) {
	base := fmt.Sprintf("%s:{%d}:", s.Prefix, source)

	return base + "samples", base + "version", base + "report"
}

func (s Store) Ping(ctx context.Context) error {
	return s.DB.Ping(ctx).Err()
}

func (s Store) snapshot(ctx context.Context, source int, point *analytics.Point) (analytics.Report, error) {
	list, version, cache := s.keys(source)

	var rows *redis.StringSliceCmd
	var seq *redis.IntCmd
	var current *redis.StringCmd

	_, err := s.DB.TxPipelined(ctx, func(p redis.Pipeliner) error {
		if point != nil {
			b, err := json.Marshal(point)
			if err != nil {
				return err
			}

			p.RPush(ctx, list, b)

			p.LTrim(ctx, list, -analytics.Window-1, -1)

			seq = p.Incr(ctx, version)

			p.Del(ctx, cache)
		} else {
			current = p.Get(ctx, version)
		}

		rows = p.LRange(ctx, list, 0, -1)
		return nil
	})

	if errors.Is(err, redis.Nil) && point == nil {
		return analytics.Report{}, ErrEmpty
	}

	if err != nil {
		return analytics.Report{}, err
	}

	var v int64

	if point == nil {
		v, err = current.Int64()
		if err != nil {
			return analytics.Report{}, err
		}
	} else {
		v = seq.Val()
	}

	if len(rows.Val()) == 0 {
		return analytics.Report{}, ErrEmpty
	}

	points := make([]analytics.Point, len(rows.Val()))
	for i, row := range rows.Val() {
		if err := json.Unmarshal([]byte(row), &points[i]); err != nil {
			return analytics.Report{}, err
		}
	}

	return analytics.Evaluate(points, v), nil
}

func (s Store) Append(ctx context.Context, source int, point analytics.Point) (analytics.Report, error) {
	return s.snapshot(ctx, source, &point)
}

var publish = redis.NewScript(`
if redis.call("GET", KEYS[1]) ~= ARGV[1] then return 0 end
redis.call("SET", KEYS[2], ARGV[2], "EX", 30)
return 1`)

func (s Store) Read(ctx context.Context, source int, bypass bool) ([]byte, string, error) {
	_, version, cache := s.keys(source)
	outcome := "bypass"

	if !bypass {
		b, err := s.DB.Get(ctx, cache).Bytes()
		if err == nil {
			return b, "hit", nil
		}

		if !errors.Is(err, redis.Nil) {
			return nil, "error", err
		}

		outcome = "miss"
	}

	r, err := s.snapshot(ctx, source, nil)
	if err != nil {
		return nil, outcome, err
	}

	b, err := json.Marshal(r)
	if err == nil && !bypass {
		if e := publish.Run(ctx, s.DB, []string{version, cache}, r.Version, b).Err(); e != nil {
			slog.Warn("cache fill failed", "error", e)
		}
	}

	return b, outcome, err
}
