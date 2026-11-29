package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/majd/ipatool/v2/pkg/appstore"
)

type publicTransport func(*http.Request) (*http.Response, error)

func (f publicTransport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func sampleResult(id, country, bundle string) map[string]any {
	n, _ := strconv.ParseInt(id, 10, 64)
	return map[string]any{"trackId": n, "trackViewUrl": "https://apps.apple.com/" + country + "/app/id" + id,
		"bundleId": bundle, "wrapperType": "software", "kind": "software"}
}

func fixtureListings(t *testing.T, lookup func(url.Values) (int, string)) regionalListings {
	t.Helper()
	r := newRegionalListings()
	r.spacing = 0
	r.client.Transport = publicTransport(func(req *http.Request) (*http.Response, error) {
		if req.URL.Host != "itunes.apple.com" || req.URL.Scheme != "https" || req.Method != "GET" ||
			req.Header.Get("Authorization") != "" || req.Header.Get("Cookie") != "" || req.Body != nil {
			return nil, errors.New("unexpected request from public storefront client")
		}
		code, body := http.StatusOK, ""
		switch req.URL.Path {
		case "/WebObjects/MZStore.woa/wa/availableStoreFronts":
			body = `<?xml version="1.0"?><plist version="1.0"><dict><key>storefronts</key><array>
<dict><key>country-code</key><string>ES</string><key>id</key><integer>143454</integer></dict>
<dict><key>country-code</key><string>RU</string><key>id</key><integer>143469</integer></dict>
</array></dict></plist>`
		case "/lookup":
			if lookup != nil {
				code, body = lookup(req.URL.Query())
			} else {
				row := sampleResult("310633997", req.URL.Query().Get("country"), lookupControls["310633997"])
				encoded, _ := json.Marshal(map[string]any{"resultCount": 1, "results": []any{row}})
				body = string(encoded)
			}
		default:
			return nil, errors.New("unexpected public route")
		}
		return &http.Response{StatusCode: code, Body: io.NopCloser(strings.NewReader(body)), Header: http.Header{}, Request: req}, nil
	})
	return r
}

func TestRegionalLookupAndFinalDownloadGate(t *testing.T) {
	const id = "492224193"
	returned := true
	calls := 0
	r := fixtureListings(t, func(q url.Values) (int, string) {
		calls++
		ids, country := strings.Split(q.Get("id"), ","), q.Get("country")
		if !slices.Contains(ids, id) || !slices.Contains(ids, "899247664") {
			t.Fatal("lookup omitted target or control")
		}
		rows := []any{sampleResult("899247664", country, lookupControls["899247664"])}
		if country == "es" && returned {
			rows = append(rows, sampleResult(id, country, "fixture.bank"))
		}
		body, _ := json.Marshal(map[string]any{"resultCount": len(rows), "results": rows})
		return 200, string(body)
	})
	s := session{store: &fixtureStore{}, listings: r, account: appstore.Account{Email: "owner@example.invalid", StoreFront: "143454-1,29"}}
	probe := request{Op: "probe", ID: id}
	get := func() response { return s.handle(request{Op: "catalog"}) }
	if got := get(); got.Error != "" || slices.Contains(got.IDs, id) || len(got.IDs) != len(probeIDs)-1 {
		t.Fatal("public catalog selection", got)
	}
	fake := s.store.(*fixtureStore)
	if got := s.handle(probe); got.Error != "listed" || fake.download.App.ID != 0 || calls != 1 {
		t.Fatal("listed probe reached account or skipped session cache", got)
	}
	returned = false
	if got := get(); got.Error != "" || !slices.Contains(got.IDs, id) || calls != 2 {
		t.Fatal("explicit catalog refresh must see a newly removed listing", got)
	}
	s.account.StoreFront = "143469-42,2"
	if got := get(); got.Error != "" || !slices.Contains(got.IDs, id) || calls != 3 {
		t.Fatal("region change was ignored", got)
	}
	s.account.StoreFront = "143454"
	returned = false
	if got := s.handle(probe); !got.Available {
		t.Fatal("delisted ID did not reach the normal licensed check", got)
	}
	returned = true
	fake.download = appstore.DownloadInput{}
	if got := s.handle(request{Op: "download", ID: id, Path: filepath.Join(t.TempDir(), "file.ipa")}); got.Error != "listed" || fake.download.App.ID != 0 {
		t.Fatal("restored listing bypassed download guard", got)
	}
}

func TestAmbiguousRegionalResultNeverAuthorizesDownload(t *testing.T) {
	const testID = "111"
	base := func(row map[string]any) string {
		b, _ := json.Marshal(map[string]any{"resultCount": 1, "results": []any{row}})
		return string(b)
	}
	wrongCountry := sampleResult("310633997", "es", lookupControls["310633997"])
	wrongControl := sampleResult("899247664", "ru", "other.app")
	statuses := []struct {
		code int
		body string
	}{
		{429, ""}, {200, "{}"}, {200, `{"resultCount":0,"results":[]}`},
		{200, base(wrongCountry)}, {200, base(wrongControl)}, {200, base(sampleResult("999", "ru", "unexpected.app"))},
		{200, `{"resultCount":2,"results":[]}`},
	}
	for _, check := range statuses {
		s := session{store: &fixtureStore{}, account: appstore.Account{Email: "test", StoreFront: "143469"},
			listings: fixtureListings(t, func(url.Values) (int, string) { return check.code, check.body })}
		if got := s.handle(request{Op: "download", ID: testID, Path: filepath.Join(t.TempDir(), "file.ipa")}); got.Error != "listing_unknown" ||
			s.store.(*fixtureStore).download.App.ID != 0 {
			t.Fatalf("invalid lookup %d/%s permitted transfer", check.code, check.body)
		}
	}
}

func TestHistoryBatchFailureCanResumeWithoutPublishingPartialRows(t *testing.T) {
	const targetCount = 120
	fail := true
	calls := 0
	owned := make([]appstore.App, targetCount)
	for i := range owned {
		owned[i] = appstore.App{ID: int64(i + 1)}
	}
	source := &historySource{result: appstore.OwnedAppsOutput{Results: owned, TotalCount: len(owned)}}
	s := session{store: source, account: appstore.Account{Email: "test", StoreFront: "143454"},
		listings: fixtureListings(t, func(q url.Values) (int, string) {
			calls++
			all := strings.Split(q.Get("id"), ",")
			if len(all) > lookupBatchSize+len(lookupControls) {
				t.Fatal("unbounded lookup request")
			}
			if fail && slices.Contains(all, "41") {
				return 503, ""
			}
			rows := []any{sampleResult("310633997", "es", lookupControls["310633997"])}
			if slices.Contains(all, "1") {
				rows = append(rows, sampleResult("1", "es", "public.app"))
			}
			body, _ := json.Marshal(map[string]any{"resultCount": len(rows), "results": rows})
			return 200, string(body)
		})}
	get := func() response { return s.handle(request{Op: "purchases", Page: 1}) }
	if res := get(); res.Error != "listing_unknown" || s.history != nil || calls != 2 {
		t.Fatal("partial snapshot published", res.Error, calls)
	}
	fail = false
	if res := get(); res.Total != targetCount-1 || res.Apps[0].ID != "2" || calls != 4 {
		t.Fatal("unable to resume successful batches", res.Error, calls)
	}
}

func TestExpiredAndMissingStorefront(t *testing.T) {
	r := fixtureListings(t, nil)
	if _, err := r.missing(context.Background(), "", []string{"101"}, false); err == nil {
		t.Fatal("guessed absent storefront")
	}
	if _, err := r.missing(context.Background(), "bad-id", []string{"101"}, false); err == nil {
		t.Fatal("guessed unknown country")
	}
	first, err := r.missing(context.Background(), "143469", []string{"101"}, false)
	if err != nil || !first["101"] {
		t.Fatal("initial lookup", err)
	}
	r.cache["101"] = listingCheck{present: true, expires: time.Now().Add(-time.Second)}
	last, err := r.missing(context.Background(), "143469", []string{"101"}, false)
	if err != nil || !last["101"] {
		t.Fatal("expired positive was reused", err)
	}
}
