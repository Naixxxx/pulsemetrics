// Package analytics evaluates an observation against its recent history.
package analytics

import (
	"math"
	"time"
)

const Window = 50

type Point struct {
	Timestamp time.Time `json:"timestamp"`
	CPU       float64   `json:"cpu"`
	RPS       float64   `json:"rps"`
}

type Estimate struct {
	Forecast float64  `json:"forecast"`
	Sigma    float64  `json:"sigma"`
	Z        *float64 `json:"z_score"`
	Anomaly  bool     `json:"anomaly"`
}

type Report struct {
	Version int64    `json:"version"`
	Latest  Point    `json:"latest"`
	History int      `json:"history"`
	Ready   bool     `json:"ready"`
	CPU     Estimate `json:"cpu"`
	RPS     Estimate `json:"rps"`
	Anomaly bool     `json:"anomaly"`
}

type moments struct {
	mean, m2 float64
}

func (m *moments) add(x float64, n int) {
	d := x - m.mean
	m.mean += d / float64(n)
	m.m2 += d * (x - m.mean)
}

func (m moments) estimate(x float64, n int) Estimate {
	if n == 0 {
		return Estimate{}
	}

	sigma := math.Sqrt(max(0, m.m2/float64(n)))
	e := Estimate{Forecast: m.mean, Sigma: sigma}

	if n == Window {
		e.Anomaly = math.Abs(x-m.mean) > 2*sigma

		if sigma > 0 {
			z := (x - m.mean) / sigma
			e.Z = &z
		}
	}

	return e
}

func Evaluate(points []Point, version int64) Report {
	n := len(points) - 1
	latest := points[n]
	history := points[max(0, n-Window):n]

	var cpu, rps moments

	for i, p := range history {
		cpu.add(p.CPU, i+1)
		rps.add(p.RPS, i+1)
	}

	n = len(history)

	c, r := cpu.estimate(latest.CPU, n), rps.estimate(latest.RPS, n)

	return Report{Version: version, Latest: latest, History: n, Ready: n == Window,
		CPU: c, RPS: r, Anomaly: c.Anomaly || r.Anomaly}
}
