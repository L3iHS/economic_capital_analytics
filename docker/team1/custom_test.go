package curve

import (
	"math"
	"testing"
)

const sample = `{"scenario_id":"ff1cf6ad-5a17-4dac-9368-c8ed6bc4f3af","version":2,"buckets":[{"upper_years":"1","stressed_rate_pct":"10"},{"upper_years":"5","stressed_rate_pct":"-1"}]}`

func TestCustomIntervals(t *testing.T) {
	c, err := ParseCustom(sample)
	if err != nil || c.GetScenarioName() != "custom-ff1cf6ad-5a17-4dac-9368-c8ed6bc4f3af-v2" {
		t.Fatal(err)
	}
	for term, want := range map[float64]float64{0: 1, 0.5: 1 / math.Sqrt(1.1), 1: 1 / 0.99, 5: math.Pow(0.99, -5)} {
		df, err := c.GetDiscountFactor(term)
		if err != nil || math.Abs(df-want) > 1e-12 {
			t.Fatalf("tenor %f: %v, %v", term, df, err)
		}
	}
	if _, err := c.GetDiscountFactor(5.001); err == nil {
		t.Fatal("extrapolated beyond the scenario")
	}
}

func TestCustomInvalid(t *testing.T) {
	for _, raw := range []string{"{}", sample + "x", `{"scenario_id":"ff1cf6ad-5a17-4dac-9368-c8ed6bc4f3af","version":1,"buckets":[{"upper_years":"1"}]}`} {
		if _, err := ParseCustom(raw); err == nil {
			t.Fatal("invalid curve accepted")
		}
	}
}
