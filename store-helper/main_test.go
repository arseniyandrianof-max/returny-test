package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net/http"
	"net/url"
	"path/filepath"
	"syscall"
	"testing"
	"time"

	"github.com/majd/ipatool/v2/pkg/appstore"
	storehttp "github.com/majd/ipatool/v2/pkg/http"
)

// Unimplemented provider methods panic if accidentally called, including Purchase.
type fixtureStore struct {
	appstore.AppStore
	login    appstore.LoginInput
	page     appstore.OwnedAppsInput
	download appstore.DownloadInput
	sinf     appstore.ReplicateSinfInput
	denied   bool
}

func (f *fixtureStore) Login(input appstore.LoginInput) (appstore.LoginOutput, error) {
	f.login = input
	if input.AuthCode == "" {
		return appstore.LoginOutput{}, appstore.ErrAuthCodeRequired
	}
	return appstore.LoginOutput{Account: appstore.Account{Email: input.Email, Password: input.Password, StoreFront: "143469-1,29"}}, nil
}

func (f *fixtureStore) OwnedApps(input appstore.OwnedAppsInput) (appstore.OwnedAppsOutput, error) {
	f.page = input
	return appstore.OwnedAppsOutput{TotalCount: 1, Results: []appstore.App{{ID: 101, BundleID: "test.app", Name: "Test"}}}, nil
}

func (f *fixtureStore) Download(input appstore.DownloadInput) (appstore.DownloadOutput, error) {
	f.download = input
	if f.denied {
		return appstore.DownloadOutput{}, appstore.ErrLicenseRequired
	}
	return appstore.DownloadOutput{DestinationPath: input.OutputPath, Sinfs: []appstore.Sinf{{ID: 111}}}, nil
}

func (f *fixtureStore) ReplicateSinf(input appstore.ReplicateSinfInput) error {
	f.sinf = input
	return nil
}

func TestAccountScopedDownload(t *testing.T) {
	provider := new(fixtureStore)
	session := session{listings: fixtureListings(t, nil), store: provider, prepare: func(context.Context) error { return nil }}
	download := request{Op: "download", ID: "101", Path: filepath.Join(t.TempDir(), "result.ipa")}
	if got := session.handle(download); got.Error != "signed_out" {
		t.Fatal("download accepted a signed-out session")
	}
	login := request{Op: "login", Account: "fixture@example.invalid", Password: "fixture-pass"}
	if got := session.handle(login); got.Error != "not_prepared" || provider.login.Email != "" {
		t.Fatal("unprepared login reached the provider or returned an incorrect error")
	}
	if got := session.handle(request{Op: "prepare"}); got.Error != "" {
		t.Fatalf("preparation failed: %s", got.Error)
	}
	if got := session.handle(login); got.Error != "verification_possible" {
		t.Fatal("ambiguous login must allow a user who received a code to enter it")
	}
	login.Code = "001234"
	if got := session.handle(login); got.Account != login.Account || session.account.Password != "" {
		t.Fatal("unexpected login response or retained password")
	}
	got := session.handle(request{Op: "purchases", Page: 1})
	if got.Total != 1 || len(got.Apps) != 1 || got.Apps[0].ID != "101" || provider.page.Account.Email != login.Account ||
		!provider.page.ReturnyAll || provider.page.Platform != "" {
		t.Fatal("complete purchase history was not scoped to selected account")
	}
	provider.denied = true
	if got := session.handle(download); got.Error != "license" || provider.sinf.PackagePath != "" {
		t.Fatal("missing license must end the download")
	}
	provider.denied = false
	if got := session.handle(download); got.Error != "" || !provider.download.ReturnyInstall || provider.download.App.ID != 101 ||
		provider.download.Account.Email != login.Account || provider.sinf.PackagePath != download.Path ||
		len(provider.sinf.Sinfs) != 1 || provider.sinf.Sinfs[0].ID != 111 {
		t.Fatal("unexpected downloaded package or license data")
	}
}

func TestCredentialStore(t *testing.T) {
	var cache credentials
	cache.Set("account", []byte("fixture-pass"))
	if _, err := cache.Get("account"); !errors.Is(err, fs.ErrNotExist) {
		t.Fatal("persisted unnecessary upstream credential record")
	}
	cache.Set("anisette-v4", []byte{1, 2, 3})
	if value, err := cache.Get("anisette-v4"); err != nil || len(value) != 3 {
		t.Fatal("in-session device provisioning state is unavailable")
	}
}

func TestProbeIsAnAuthenticatedSingleOffer(t *testing.T) {
	f := new(fixtureStore)
	s := session{store: f, listings: fixtureListings(t, nil)}
	req := request{Op: "probe", ID: "492224193"}
	if got := s.handle(req); got.Error != "signed_out" {
		t.Fatalf("signed-out probe: %q", got.Error)
	}
	s.account = appstore.Account{Email: "fixture@example.invalid", StoreFront: "143469"}
	for _, invalid := range []request{
		{Op: "probe", ID: "not-an-id"}, {Op: "probe", ID: "101"}, {Op: "probe", ID: "492224193", Path: "example.ipa"},
		{Op: "probe", ID: "492224193", Account: "another@example.invalid"},
	} {
		if got := s.handle(invalid); got.Error != "input" || f.download.App.ID != 0 {
			t.Fatalf("accepted an invalid probe")
		}
	}
	f.denied = true
	if got := s.handle(req); got.Error != "license" {
		t.Fatalf("denial classification = %q, want license", got.Error)
	}
	f.denied = false
	got := s.handle(req)
	wire, err := json.Marshal(got)
	if err != nil || string(wire) != `{"available":true}` {
		t.Fatalf("unexpected offer fields: %s", wire)
	}
	if f.download.App.ID != 492224193 || f.download.Account.Email != s.account.Email ||
		f.download.Platform != appstore.PlatformIPhone || f.download.OutputPath != "" ||
		f.download.ExternalVersionID != "" || f.download.ReturnyInstall || !f.download.ReturnyCheckOffer || f.sinf.PackagePath != "" {
		t.Fatal("probe did not use the current account and a single, unpinned iPhone offer")
	}
	download := request{Op: "download", ID: req.ID, Path: filepath.Join(t.TempDir(), "result.ipa")}
	if got := s.handle(download); got.Error != "" || !f.download.ReturnyCheckOffer || !f.download.ReturnyInstall {
		t.Fatal("catalog download must recheck the selected offer")
	}
}

func TestEveryCatalogIDProbesTheSignedInAccount(t *testing.T) {
	f := new(fixtureStore)
	s := session{store: f, listings: fixtureListings(t, nil), account: appstore.Account{Email: "fixture@example.invalid", StoreFront: "143469"}}
	for id, numeric := range probeIDs {
		result := s.handle(request{Op: "probe", ID: id})
		if !result.Available || result.Error != "" || f.download.App.ID != numeric ||
			f.download.Account.Email != s.account.Email || !f.download.ReturnyCheckOffer || f.download.ReturnyInstall {
			t.Errorf("incorrect account-bound probe for %s", id)
		}
	}
}

func TestPrepareIsIsolatedBoundedAndIdempotent(t *testing.T) {
	var calls int
	s := session{prepare: func(ctx context.Context) error {
		deadline, ok := ctx.Deadline()
		if !ok || time.Until(deadline) <= 0 || time.Until(deadline) > 30*time.Minute {
			t.Fatal("missing preparation deadline")
		}
		calls++
		return nil
	}} // nil app store: any use of Login, Purchase, or a session service will panic.
	for _, req := range []request{
		{Op: "prepare", Account: "example"}, {Op: "prepare", Password: "fixture"},
		{Op: "prepare", Code: "123456"}, {Op: "prepare", Page: 1},
	} {
		if got := s.handle(req); got.Error != "input" || calls != 0 {
			t.Fatalf("preparation accepted unexpected data")
		}
	}
	for i := 0; i < 2; i++ {
		if got := s.handle(request{Op: "prepare"}); got.Error != "" || got.Account != "" {
			t.Fatalf("unexpected preparation result: %#v", got)
		}
	}
	if calls != 1 || s.account.Email != "" {
		t.Fatal("preparation changed session state or repeated work")
	}
	if got := s.handle(request{Op: "purchases", Page: 1}); got.Error != "signed_out" {
		t.Fatal("preparation authorized purchase history")
	}
}

func TestPreparationCanRetryAfterFailure(t *testing.T) {
	calls := 0
	s := session{prepare: func(context.Context) error {
		calls++
		if calls == 1 {
			return fmt.Errorf("component retrieval: %w", context.DeadlineExceeded)
		}
		return nil
	}}
	if got := s.handle(request{Op: "prepare"}); got.Error != "prepare_timeout" {
		t.Fatalf("timeout classification: %q", got.Error)
	}
	if got := s.handle(request{Op: "prepare"}); got.Error != "" || calls != 2 {
		t.Fatal("failed initialization was incorrectly cached")
	}
}

func TestSafeLoginAndPreparationErrors(t *testing.T) {
	const secret = "untrusted details"
	timeout := &url.Error{Op: "Get", URL: secret, Err: context.DeadlineExceeded}
	tcp := &storehttp.TransportError{Err: io.ErrUnexpectedEOF}
	response := func(status int) error {
		return fmt.Errorf("upstream: %w", &storehttp.UnexpectedResponseError{StatusCode: status, Snippet: secret})
	}
	cases := []struct {
		err             error
		operation, want string
	}{
		{timeout, "auth", "timeout"},
		{tcp, "auth", "network"},
		{response(http.StatusTooManyRequests), "auth", "rate_limited"},
		{response(http.StatusServiceUnavailable), "auth", "auth_service"},
		{response(http.StatusNoContent), "auth", "auth_response"},
		{errors.New(secret), "auth", "auth"},
		{appstore.ErrReturnyCredentialsRejected, "auth", "credentials_rejected"},
		{appstore.ErrReturnyUnverifiedCode, "auth", "unverified_code"},
		{timeout, "prepare", "prepare_timeout"},
		{tcp, "prepare", "prepare_network"},
		{errors.New(secret), "prepare", "prepare"},
		{timeout, "download", "download_request_timeout"},
		{&appstore.ReturnyTransferError{Err: timeout}, "download", "download_transfer_timeout"},
		{&appstore.ReturnyTransferError{Err: syscall.ECONNRESET}, "download", "network"},
		{fmt.Errorf("failed to validate package platform: %w", io.ErrUnexpectedEOF), "download", "package"},
		{&appstore.ReturnyTransferError{Err: &fs.PathError{Op: "write", Path: secret, Err: syscall.ENOSPC}}, "download", "storage"},
		{appstore.ErrPasswordTokenExpired, "download", "expired"},
	}
	for _, tc := range cases {
		if got := classify(tc.err, tc.operation); got.Error != tc.want || got.Account != "" {
			t.Errorf("%s error = %#v, want %q", tc.operation, got, tc.want)
		}
	}
}
