package main

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/majd/ipatool/v2/pkg/appstore"
)

type historySource struct {
	appstore.AppStore
	result appstore.OwnedAppsOutput
	err    error
	calls  int
	input  appstore.OwnedAppsInput
}

func (h *historySource) OwnedApps(input appstore.OwnedAppsInput) (appstore.OwnedAppsOutput, error) {
	h.calls++
	h.input = input
	return h.result, h.err
}

func TestHistoryDeadlineCanRetryInExistingSession(t *testing.T) {
	source := &historySource{err: context.DeadlineExceeded}
	s := session{store: source, listings: fixtureListings(t, nil), account: appstore.Account{Email: "owner@example.invalid", StoreFront: "143469"}}
	req := request{Op: "purchases", Page: 1}
	if res := s.handle(req); res.Error != "history_timeout" {
		t.Fatalf("history timeout returned %q", res.Error)
	}
	if source.input.ReturnyContext == nil {
		t.Fatal("history ran without an operation deadline")
	}
	deadline, bounded := source.input.ReturnyContext.Deadline()
	if !bounded || time.Until(deadline) <= 0 || time.Until(deadline) >= 3*time.Minute {
		t.Fatal("history deadline must expire before the host kills the session")
	}
	source.err = nil
	if res := s.handle(req); res.Error != "" || source.calls != 2 {
		t.Fatal("retry could not use the original session")
	}
}

func TestHistoryReadsOneSnapshotInBoundedPages(t *testing.T) {
	apps := make([]appstore.App, 205)
	for i := range apps {
		apps[i].ID = int64(i + 1)
	}
	apps[99].Platforms = []appstore.Platform{appstore.PlatformMacOS}
	apps[100].Platforms = []appstore.Platform{appstore.PlatformUnknown}
	apps[100].PurchaseDate = time.Date(2017, 2, 1, 0, 0, 0, 0, time.UTC)
	source := &historySource{result: appstore.OwnedAppsOutput{TotalCount: len(apps), Results: apps}}
	s := session{store: source, listings: fixtureListings(t, nil), account: appstore.Account{Email: "owner@example.invalid", StoreFront: "143469"}}
	get := func(page int) response { return s.handle(request{Op: "purchases", Page: page}) }
	first, second, third, beyond := get(1), get(2), get(3), get(4)
	if first.Total != 204 || len(first.Apps) != 100 || len(second.Apps) != 100 || len(third.Apps) != 4 ||
		second.Apps[0].ID != "102" || third.Apps[3].ID != "205" || beyond.Total != 204 || len(beyond.Apps) != 0 {
		t.Fatal("paging lost a purchase, exceeded the IPC batch size, or returned the wrong total")
	}
	if source.calls != 1 || source.input.Platform != "" || source.input.Account.Email != s.account.Email {
		t.Fatal("history must use a single complete account-scoped fetch")
	}
	if first.Apps[99].Purchased != "2017-02-01" || second.Apps[0].Purchased != "" ||
		first.Apps[99].ID != "101" || first.Apps[99].Platforms[0] != appstore.PlatformUnknown {
		t.Fatal("purchase date or platform lost on the wire")
	}
	// A failed refresh must not replace the previous successful view with
	// partial data, even when the provider supplies both results and an error.
	source.result = appstore.OwnedAppsOutput{}
	source.err = errors.New("incomplete refresh")
	if get(1).Error != "history" || len(get(2).Apps) != 100 || source.calls != 2 {
		t.Fatal("failed refresh discarded the previous snapshot")
	}
	source.err = nil
	if got := get(1); got.Error != "" || got.Total != 0 || len(got.Apps) != 0 {
		t.Fatal("empty history was not published")
	}
	if get(2).Total != 0 || source.calls != 3 {
		t.Fatal("empty snapshot was fetched again")
	}
	if get(0).Error != "input" || get(1_000_001).Error != "input" || source.calls != 3 {
		t.Fatal("out-of-bounds page reached provider")
	}
}
