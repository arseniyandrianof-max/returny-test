package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"maps"
	"net/http"
	"net/url"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/majd/ipatool/v2/pkg/appstore"
	storehttp "github.com/majd/ipatool/v2/pkg/http"
)

const lookupBatchSize = 40 // Below the default Lookup result cap even with both controls.
const listingLifetime = 30 * time.Minute
const catalogTimeout = 30 * time.Second

var errListing = errors.New("regional listing is unconfirmed")
var countryFormat = regexp.MustCompile(`^[a-z]{2}$`)

var lookupControls = map[string]string{
	"310633997": "net.whatsapp.WhatsApp",
	"899247664": "com.apple.TestFlight",
}

type listingCheck struct {
	present bool
	expires time.Time
}

// One helper serves one signed-in account. Nothing is persisted; successful
// batches can be reused when a later batch or the complete history refresh fails.
type regionalListings struct {
	client     *http.Client
	spacing    time.Duration
	nextLookup time.Time
	storefront string
	country    string
	cache      map[string]listingCheck
}

func newRegionalListings() regionalListings {
	return regionalListings{
		client: &http.Client{
			Timeout: 15 * time.Second,
			// Public metadata routes are fixed; redirects might change stores.
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
		spacing: 3 * time.Second,
	}
}

func (r *regionalListings) read(ctx context.Context, endpoint string, headers map[string]string) ([]byte, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return nil, errListing
	}
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	res, err := r.client.Do(req)
	if err != nil {
		return nil, err
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		return nil, errListing
	}
	const maxPayload = 12 << 20
	data, err := io.ReadAll(io.LimitReader(res.Body, maxPayload+1))
	if err != nil || len(data) > maxPayload {
		return nil, errListing
	}
	return data, nil
}

func (r *regionalListings) resolve(ctx context.Context, storefront string) error {
	if r.client == nil || storefront == "" {
		return errListing
	}
	if r.storefront == storefront && r.country != "" {
		return nil
	}
	country, err := appstore.ReturnyStorefrontCountry(storefront, func(req storehttp.Request) (storehttp.Result[[]byte], error) {
		data, err := r.read(ctx, req.URL, req.Headers)
		return storehttp.Result[[]byte]{StatusCode: http.StatusOK, Data: data}, err
	})
	country = strings.ToLower(country)
	if err != nil || !countryFormat.MatchString(country) {
		return errListing
	}
	r.storefront, r.country, r.cache = storefront, country, make(map[string]listingCheck)
	return nil
}

func (r *regionalListings) lookup(ctx context.Context, ids []string) (map[string]bool, error) {
	delay := time.Until(r.nextLookup)
	if delay > 0 {
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		case <-time.After(delay):
		}
	}
	r.nextLookup = time.Now().Add(r.spacing)
	requested := make(map[string]bool, len(ids)+len(lookupControls))
	for _, id := range ids {
		requested[id] = true
	}
	for id := range lookupControls {
		requested[id] = true
	}
	values := url.Values{"country": {r.country}, "id": {strings.Join(slices.Sorted(maps.Keys(requested)), ",")}}
	data, err := r.read(ctx, "https://itunes.apple.com/lookup?"+values.Encode(), nil)
	if err != nil {
		return nil, err
	}
	var payload struct {
		ResultCount *int `json:"resultCount"`
		Results     []struct {
			ID      int64  `json:"trackId"`
			URL     string `json:"trackViewUrl"`
			Bundle  string `json:"bundleId"`
			Wrapper string `json:"wrapperType"`
			Kind    string `json:"kind"`
		} `json:"results"`
	}
	if json.Unmarshal(data, &payload) != nil || payload.ResultCount == nil || *payload.ResultCount != len(payload.Results) || payload.Results == nil {
		return nil, errListing
	}
	found := make(map[string]bool, len(payload.Results))
	hasControl := false
	for _, row := range payload.Results {
		id := strconv.FormatInt(row.ID, 10)
		u, err := url.Parse(row.URL)
		pathPrefix := "/" + r.country + "/app/"
		if err != nil || u.Scheme != "https" || u.Host != "apps.apple.com" || u.User != nil ||
			!strings.HasPrefix(u.Path, pathPrefix) || !strings.HasSuffix(u.Path, "/id"+id) ||
			!requested[id] || found[id] || row.Wrapper != "software" || row.Bundle == "" {
			return nil, errListing
		}
		found[id] = true // An extant iPad/Mac listing also isn't an absent product.
		if expected, control := lookupControls[id]; control {
			if row.Bundle != expected || row.Kind != "software" {
				return nil, errListing
			}
			hasControl = true
		}
	}
	if !hasControl {
		return nil, errListing
	}
	return found, nil
}

func (r *regionalListings) missing(ctx context.Context, storefront string, ids []string, fresh bool) (map[string]bool, error) {
	missing := make(map[string]bool)
	if len(ids) == 0 {
		return missing, nil
	}
	if err := r.resolve(ctx, storefront); err != nil {
		return nil, err
	}
	now := time.Now()
	maps.DeleteFunc(r.cache, func(_ string, v listingCheck) bool { return !now.Before(v.expires) })
	var pending []string
	for _, id := range ids {
		if checked, ok := r.cache[id]; !fresh && ok {
			missing[id] = !checked.present
		} else {
			pending = append(pending, id)
		}
	}
	for batch := range slices.Chunk(pending, lookupBatchSize) {
		found, err := r.lookup(ctx, batch)
		if err != nil {
			return nil, err
		}
		expires := time.Now().Add(listingLifetime)
		for _, id := range batch {
			r.cache[id] = listingCheck{present: found[id], expires: expires}
			missing[id] = !found[id]
		}
	}
	return missing, nil
}

func (s *session) recoveryCatalog() response {
	ctx, cancel := context.WithTimeout(context.Background(), catalogTimeout)
	defer cancel()
	ids := slices.Sorted(maps.Keys(probeIDs))
	missing, err := s.listings.missing(ctx, s.account.StoreFront, ids, true)
	if err != nil {
		return failure("listing_unknown")
	}
	return response{IDs: slices.DeleteFunc(ids, func(id string) bool { return !missing[id] })}
}

func (s *session) checkRecoveryID(id string, fresh bool) response {
	ctx, cancel := context.WithTimeout(context.Background(), catalogTimeout)
	defer cancel()
	missing, err := s.listings.missing(ctx, s.account.StoreFront, []string{id}, fresh)
	if err != nil {
		return failure("listing_unknown")
	}
	if !missing[id] {
		return failure("listed")
	}
	return response{}
}
