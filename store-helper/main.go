// returny-store runs one short-lived ipatool session on private standard streams.
package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net"
	"net/http"
	"net/http/cookiejar"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/majd/ipatool/v2/pkg/appstore"
	storehttp "github.com/majd/ipatool/v2/pkg/http"
	"github.com/majd/ipatool/v2/pkg/util/machine"
	"github.com/majd/ipatool/v2/pkg/util/operatingsystem"
	"golang.org/x/net/publicsuffix"
)

const version = "10/ipatool-2.8.1"
const prepareTimeout = 30 * time.Minute

// ipatool accepts pluggable credential and cookie stores. Both live only in
// this process and are isolated from the user's standalone ipatool sessions.
type credentials struct{ values sync.Map }

func (c *credentials) Get(key string) ([]byte, error) {
	value, ok := c.values.Load(key)
	if !ok {
		return nil, fs.ErrNotExist
	}
	return value.([]byte), nil
}
func (c *credentials) Set(key string, value []byte) error {
	// ipatool's CLI uses this record to reopen a session and retry with the
	// password. Our process passes its authenticated account explicitly.
	if key == "account" {
		return nil
	}
	c.values.Store(key, value)
	return nil
}
func (c *credentials) Remove(key string) error {
	c.values.Delete(key)
	return nil
}

type cookies struct{ *cookiejar.Jar }

func (cookies) Save() error { return nil }

type request struct {
	Op       string
	Account  string
	Password string
	Code     string
	ID       string
	Path     string
	Page     int
}

type response struct {
	IDs       []string  `json:"ids,omitempty"`
	Error     string    `json:"error,omitempty"`
	Account   string    `json:"account,omitempty"`
	Apps      []listing `json:"apps,omitempty"`
	Total     int       `json:"total,omitempty"`
	Available bool      `json:"available,omitempty"`
	Version   string    `json:"version,omitempty"`
}

type session struct {
	listings regionalListings
	prepare  func(context.Context) error
	prepared bool
	store    appstore.AppStore
	account  appstore.Account
	history  []listing
}

func failure(code string) response { return response{Error: code} }

func classify(err error, fallback string) response {
	fmt.Fprintf(os.Stderr, "CLASSIFY: fallback=%s err=%v type=%T\n", fallback, err, err)
	// Apple and transport diagnostics can include account data and signed URLs.
	// Expose only error categories via the private protocol.
	var network net.Error
	var dns *net.DNSError
	var transport *storehttp.TransportError
	var httpResponse *storehttp.UnexpectedResponseError
	var pathErr *fs.PathError
	var transfer *appstore.ReturnyTransferError
	switch {
	case errors.Is(err, errNativeWait):
		return failure("runtime_wait")
	case errors.Is(err, errNativeBlocked):
		return failure("runtime_blocked")
	case errors.Is(err, errNativeLoad):
		return failure("runtime_load")
	case fallback == "prepare" && errors.Is(err, context.Canceled):
		return failure("prepare")
	case fallback == "prepare" && errors.As(err, &dns):
		return failure("prepare_dns")
	case errors.Is(err, errPrepareConnection):
		return failure("prepare_network")
	case errors.Is(err, appstore.ErrReturnyCredentialsRejected):
		return failure("credentials_rejected")
	case errors.Is(err, appstore.ErrAuthCodeRequired):
		// The pinned client also reports this for an ambiguous BadLogin.
		return failure("verification_possible")
	case errors.Is(err, appstore.ErrReturnyUnverifiedCode):
		return failure("unverified_code")
	case errors.Is(err, appstore.ErrPasswordTokenExpired):
		return failure("expired")
	case errors.Is(err, appstore.ErrLicenseRequired):
		return failure("license")
	case errors.Is(err, appstore.ErrAppNotFound), errors.Is(err, appstore.ErrTemporarilyUnavailable):
		return failure("unavailable")
	case fallback == "download" && errors.As(err, &pathErr):
		return failure("storage")
	case fallback == "download" && (strings.HasPrefix(err.Error(), "failed to validate package platform:") ||
		strings.HasPrefix(err.Error(), "failed to apply patches:")):
		return failure("package")
	case errors.Is(err, context.DeadlineExceeded), errors.As(err, &network) && network.Timeout():
		if fallback == "prepare" {
			return failure("prepare_timeout")
		}
		if fallback == "download" {
			if errors.As(err, &transfer) {
				return failure("download_transfer_timeout")
			}
			return failure("download_request_timeout")
		}
		return failure("timeout")
	case errors.As(err, &httpResponse):
		if httpResponse.StatusCode == http.StatusTooManyRequests {
			return failure("rate_limited")
		}
		if fallback == "auth" {
			if httpResponse.StatusCode >= 500 && httpResponse.StatusCode < 600 {
				return failure("auth_service")
			}
			return failure("auth_response")
		}
		return failure(fallback)
	case errors.As(err, &pathErr):
		return failure("storage")
	case errors.As(err, &network), errors.As(err, &transport), errors.Is(err, io.EOF), errors.Is(err, io.ErrUnexpectedEOF):
		if fallback == "prepare" {
			return failure("prepare_network")
		}
		return failure("network")
	default:
		return failure(fallback)
	}
}

func (s *session) handle(req request) response {
	// Preparing publicly available runtime components does not use the Apple
	// Account. The protocol accepts this operation without credential fields.
	if req.Op == "prepare" {
		if req != (request{Op: "prepare"}) {
			return failure("input")
		}
		if !s.prepared {
			ctx, cancel := context.WithTimeout(context.Background(), prepareTimeout)
			defer cancel()
			if err := s.prepare(ctx); err != nil {
				return classify(err, "prepare")
			}
			s.prepared = true
		}
		return response{}
	}
	if req.Op == "login" {
		if s.account.Email != "" || req.Account == "" || req.Password == "" {
			return failure("input")
		}
		if !s.prepared {
			return failure("not_prepared")
		}
		login, err := s.store.Login(appstore.LoginInput{Email: req.Account, Password: req.Password, AuthCode: req.Code})
		fmt.Fprintf(os.Stderr, "LOGIN result: err=%v account_email=%q\n", err, login.Account.Email)
		if err != nil {
			return classify(err, "auth")
		}
		if login.Account.Email == "" {
			return failure("auth")
		}
		s.account = login.Account
		s.account.Password = ""
		return response{Account: s.account.Email}
	}
	if s.account.Email == "" {
		return failure("signed_out")
	}
	switch req.Op {
	case "catalog":
		if req != (request{Op: "catalog"}) {
			return failure("input")
		}
		return s.recoveryCatalog()
	case "probe":
		return s.probe(req)
	case "purchases":
		return s.purchasePage(req.Page)
	case "download":
		id, err := strconv.ParseInt(req.ID, 10, 64)
		if err != nil || id <= 0 || req.ID != strconv.FormatInt(id, 10) || !filepath.IsAbs(req.Path) || filepath.Ext(req.Path) != ".ipa" {
			return failure("input")
		}
		// The parent allocates a new private working directory for each transfer.
		// A leftover partial file must never become an input to another download.
		for _, path := range []string{req.Path, req.Path + ".tmp"} {
			if _, err := os.Lstat(path); !errors.Is(err, fs.ErrNotExist) {
				return failure("storage")
			}
		}
		if result := s.checkRecoveryID(req.ID, true); result.Error != "" {
			return result
		}
		ctx, cancel := context.WithTimeout(context.Background(), 60*time.Minute)
		defer cancel()
		progress, stopProgress := downloadProgress(req.Path + ".progress")
		defer stopProgress()
		out, err := s.store.Download(appstore.DownloadInput{
			Context: ctx, Account: s.account, App: appstore.App{ID: id}, ReturnyInstall: true,
			ReturnyCheckOffer: true,
			Platform:          appstore.PlatformIPhone, OutputPath: req.Path, Progress: progress,
		})
		if err != nil {
			return classify(err, "download")
		}
		if out.DestinationPath != req.Path {
			return failure("package")
		}
		// Perform the same packaging step as the upstream CLI. sinf data is
		// supplied by Apple for this authenticated request.
		err = s.store.ReplicateSinf(appstore.ReplicateSinfInput{Sinfs: out.Sinfs, PackagePath: req.Path})
		if err != nil {
			return classify(err, "package")
		}
		return response{}
	default:
		return failure("input")
	}
}

func main() {
	if len(os.Args) == 2 && os.Args[1] == "--version" {
		fmt.Printf("%s/%s\n", version, catalogFingerprint())
		return
	}
	if runtime.GOOS == "darwin" && len(os.Args) == 2 && os.Args[1] == "--check-native" {
		if err := prepareNative(context.Background()); err != nil {
			fmt.Fprintln(os.Stderr, "Native component check failed.")
			os.Exit(1)
		}
		return
	}
	if len(os.Args) != 1 {
		os.Exit(2)
	}
	jar, err := cookiejar.New(&cookiejar.Options{PublicSuffixList: publicsuffix.List})
	if err != nil {
		os.Exit(1)
	}
	// The dependency creates new http.Client values with the default transport.
	// Configure the helper's private process before creating any clients.
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.DialContext = retryAssetDNS(transport.DialContext, 500*time.Millisecond)
	http.DefaultTransport = transport
	system := operatingsystem.New()
	current := session{listings: newRegionalListings(), prepare: prepareRuntime, store: appstore.NewAppStore(appstore.Args{
		Keychain: &credentials{}, CookieJar: cookies{jar},
		OperatingSystem: system, Machine: machine.New(machine.Args{OS: system}),
	})}
	serve(&current, os.Stdin, os.Stdout)
}

func serve(current *session, input io.Reader, output io.Writer) {
	requests := bufio.NewScanner(input)
	responses := json.NewEncoder(output)
	for requests.Scan() {
		var req request
		res := failure("input")
		if json.Unmarshal(requests.Bytes(), &req) == nil {
			res = current.handle(req)
		}
		// A blocked native loader cannot be interrupted by a Go context.
		// Exit this helper after the reply, releasing its outstanding OS call.
		if responses.Encode(res) != nil || res.Error == "runtime_wait" {
			return
		}
	}
}
