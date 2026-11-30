package main

import (
	"context"
	"fmt"
	"os"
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

// Fallback storefront→country when the apps.apple.com endpoint is blocked.
var storefrontCountry = map[string]string{
	"143441": "us", "143442": "fr", "143443": "de", "143444": "gb",
	"143445": "at", "143446": "be", "143447": "fi", "143448": "gr",
	"143449": "ie", "143450": "it", "143451": "lu", "143452": "nl",
	"143453": "pt", "143454": "es", "143455": "ca", "143456": "se",
	"143457": "no", "143458": "dk", "143459": "ch", "143460": "au",
	"143461": "nz", "143462": "jp", "143463": "hk", "143464": "sg",
	"143465": "cn", "143466": "kr", "143467": "in", "143468": "mx",
	"143469": "ru", "143470": "tw", "143471": "vn", "143472": "za",
	"143473": "my", "143474": "ph", "143475": "id", "143476": "pk",
	"143477": "pl", "143478": "sa", "143479": "ae", "143480": "tr",
	"143481": "th", "143482": "il", "143483": "eg", "143484": "cz",
	"143485": "hr", "143486": "hu", "143487": "sk", "143488": "ro",
	"143489": "ua", "143501": "br", "143503": "cl", "143504": "co",
	"143505": "cr", "143507": "ec", "143508": "sv", "143509": "gt",
	"143510": "hn", "143511": "jm", "143512": "ni", "143513": "pa",
	"143514": "py", "143515": "pe", "143516": "do", "143517": "ve",
	"143518": "ar", "143519": "bo", "143520": "bg", "143521": "cy",
	"143523": "ee", "143524": "lv", "143525": "lt", "143526": "mt",
	"143528": "md", "143529": "am", "143530": "by", "143531": "kz",
	"143532": "al", "143533": "dz", "143534": "ao", "143535": "az",
	"143536": "bh", "143538": "bz", "143539": "bj", "143540": "bt",
	"143555": "si", "143556": "mw", "143557": "jo", "143558": "kw",
	"143559": "lb", "143560": "mk", "143561": "mg", "143562": "ml",
	"143563": "mr", "143564": "mu", "143566": "np", "143567": "ne",
	"143568": "om", "143571": "qa", "143572": "rs", "143573": "lk",
	"143575": "tz", "143576": "tn", "143577": "ug", "143578": "uy",
	"143579": "uz", "143580": "ye",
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
		fmt.Fprintf(os.Stderr, "RESOLVE API FAIL: storefront=%s country=%q err=%v, trying fallback\n", storefront, country, err)
		identifier, _, _ := strings.Cut(strings.TrimSpace(storefront), ",")
		identifier, _, _ = strings.Cut(identifier, "-")
		if cc, ok := storefrontCountry[identifier]; ok {
			country = cc
			fmt.Fprintf(os.Stderr, "RESOLVE FALLBACK OK: %s -> %s\n", identifier, cc)
		} else {
			fmt.Fprintf(os.Stderr, "RESOLVE FALLBACK MISS: identifier=%s\n", identifier)
			return errListing
		}
	}
	fmt.Fprintf(os.Stderr, "RESOLVE OK: storefront=%s country=%s\n", storefront, country)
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
	lookupURL := "https://itunes.apple.com/lookup?"+values.Encode()
	fmt.Fprintf(os.Stderr, "LOOKUP: url=%s\n", lookupURL)
	data, err := r.read(ctx, lookupURL, nil)
	if err != nil {
		fmt.Fprintf(os.Stderr, "LOOKUP READ FAIL: err=%v\n", err)
		return nil, err
	}
	fmt.Fprintf(os.Stderr, "LOOKUP DATA: len=%d preview=%.300s\n", len(data), string(data))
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
	fmt.Fprintf(os.Stderr, "PROBE: storefront=%s ids=%d\n", s.account.StoreFront, len(ids))
	missing, err := s.listings.missing(ctx, s.account.StoreFront, ids, true)
	if err != nil {
		fmt.Fprintf(os.Stderr, "PROBE FAIL: err=%v\n", err)
		return failure("listing_unknown")
	}
	fmt.Fprintf(os.Stderr, "PROBE OK: missing=%d\n", len(missing))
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
