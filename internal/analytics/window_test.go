package analytics

import (
	"math"
	"testing"
)

func TestWindow(t *testing.T) {
	points := []Point{{RPS: 99999}}

	for i := range Window {
		points = append(points, Point{CPU: 40, RPS: 99 + 2*float64(i%2)})
	}

	if Evaluate(points[:Window], 50).Ready {
		t.Fatal("premature detection")
	}

	for _, value := range []float64{98, 102, 97.99, 102.01} {
		r := Evaluate(append(points, Point{CPU: 40, RPS: value}), 52)
		if !r.Ready || r.History != 50 || r.RPS.Forecast != 100 || r.RPS.Sigma != 1 ||
			r.RPS.Z == nil || *r.RPS.Z != value-100 || r.Anomaly != (math.Abs(value-100) > 2) {
			t.Errorf("incorrect boundary or expired history: %+v", r)
		}
	}
}

func TestFlatSignal(t *testing.T) {
	points := make([]Point, Window+1)

	points[Window].CPU = 1

	r := Evaluate(points, 51)

	if !r.Anomaly || r.CPU.Z != nil || !r.CPU.Anomaly || r.RPS.Anomaly {
		t.Fatal(r)
	}
}
