package curve

import (
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"regexp"
	"sort"
)

// Custom is a frozen IRRBB Monitor revision shared by both dates of one run.
// Rates are percentages after shocks. Boundaries are contiguous, starting at zero.
type Custom struct {
	ID      string       `json:"scenario_id"`
	Version int          `json:"version"`
	Buckets []CustomBand `json:"buckets"`
}

type CustomBand struct {
	Upper float64  `json:"upper_years,string"`
	Rate  *float64 `json:"stressed_rate_pct,string"`
}

var uuid = regexp.MustCompile(`^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$`)

func ParseCustom(raw string) (*Custom, error) {
	var c Custom
	if len(raw) > 32768 || json.Unmarshal([]byte(raw), &c) != nil ||
		!uuid.MatchString(c.ID) || c.Version < 1 || len(c.Buckets) < 1 || len(c.Buckets) > 100 {
		return nil, errors.New("invalid custom curve revision")
	}
	start := 0.0
	for _, b := range c.Buckets {
		if !(b.Upper > start && b.Upper <= 100) || b.Rate == nil || !(*b.Rate > -100 && *b.Rate <= 100) {
			return nil, errors.New("invalid custom curve interval")
		}
		start = b.Upper
	}
	return &c, nil
}

func (c *Custom) GetScenarioName() string {
	return fmt.Sprintf("custom-%s-v%d", c.ID, c.Version)
}

// custom_buckets_v1: [lower, upper), except the final upper boundary is included.
func (c *Custom) GetDiscountFactor(t float64) (float64, error) {
	n := len(c.Buckets)
	if !(t >= 0 && t <= c.Buckets[n-1].Upper) {
		return 0, fmt.Errorf("outside custom curve horizon: %g years", t)
	}
	i := sort.Search(n-1, func(i int) bool { return t < c.Buckets[i].Upper })
	df := math.Pow(1+*c.Buckets[i].Rate/100, -t)
	if !(df > 0) || math.IsInf(df, 0) {
		return 0, errors.New("invalid custom discount factor")
	}
	return df, nil
}
