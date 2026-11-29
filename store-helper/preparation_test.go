package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"sync/atomic"
	"testing"
	"time"
)

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(req *http.Request) (*http.Response, error) { return f(req) }

type closingBody struct {
	io.Reader
	closed *atomic.Int32
}

func (r closingBody) Close() error { r.closed.Add(1); return nil }

func TestColdPreparationChecksBothPublicHostsConcurrently(t *testing.T) {
	root := t.TempDir()
	started := make(chan string, 2)
	unblock := make(chan struct{})
	var closed atomic.Int32
	transport := roundTripFunc(func(req *http.Request) (*http.Response, error) {
		if req.Method != "HEAD" || req.URL.Scheme != "https" || req.URL.RawQuery != "" || req.URL.User != nil || req.Header.Get("Authorization") != "" || req.Header.Get("Cookie") != "" {
			t.Error("unexpected request shape")
		}
		deadline, ok := req.Context().Deadline()
		if !ok || time.Until(deadline) > 8*time.Second {
			t.Error("missing short deadline")
		}
		started <- req.URL.Hostname()
		select {
		case <-unblock:
		case <-req.Context().Done():
			return nil, req.Context().Err()
		}
		return &http.Response{StatusCode: 405, Body: closingBody{closed: &closed}, Header: make(http.Header)}, nil
	})
	result := make(chan error, 1)
	go func() { result <- checkRuntimeConnectivity(context.Background(), root, transport) }()
	expected := map[string]bool{"updates.cdn-apple.com": true, "wkms-public.apple.com": true}
	for i := 0; i < 2; i++ {
		select {
		case host := <-started:
			if !expected[host] {
				t.Errorf("unexpected or duplicate host %q", host)
			}
			delete(expected, host)
		case <-time.After(time.Second):
			close(unblock)
			t.Fatal("probes did not start concurrently")
		}
	}
	close(unblock)
	if err := <-result; err != nil || closed.Load() != 2 {
		t.Fatal("ordinary HTTP status must count as reachable and all bodies close")
	}
}

func TestConnectivitySkipsCompleteCurrentAndLegacyCaches(t *testing.T) {
	for _, format := range []string{"v5", "v4"} {
		root := t.TempDir()
		dir := filepath.Join(root, "ipatool", "sap", "apple-assets-macos-27-26A434-arm64-"+format)
		if err := os.MkdirAll(dir, 0700); err != nil {
			t.Fatal(err)
		}
		for _, name := range []string{"AppleMediaServices", "adid", "commerce", "CoreFP", "CoreFP.icxs", "fairplayd", "FairPlayIOKit"} {
			if err := os.WriteFile(filepath.Join(dir, name), []byte("cached"), 0600); err != nil {
				t.Fatal(err)
			}
		}
		if err := checkRuntimeConnectivity(context.Background(), root, roundTripFunc(func(*http.Request) (*http.Response, error) {
			t.Error("warm cache unexpectedly contacted network")
			return nil, errors.New("offline")
		})); err != nil {
			t.Fatal(err)
		}
		if err := os.Remove(filepath.Join(dir, "CoreFP")); err != nil {
			t.Fatal(err)
		}
		var called atomic.Int32
		if err := checkRuntimeConnectivity(context.Background(), root, roundTripFunc(func(*http.Request) (*http.Response, error) {
			called.Add(1)
			return nil, &net.DNSError{Name: "sensitive.example", Err: "i/o timeout", IsTimeout: true}
		})); err == nil || called.Load() == 0 || classify(err, "prepare").Error != "prepare_dns" {
			t.Fatal("incomplete cache must detect DNS outage")
		}
	}
}

func TestPreparationResolverErrorIsRedacted(t *testing.T) {
	dns := &net.DNSError{Name: "private-host", Server: "private-address", Err: "i/o timeout", IsTimeout: true}
	wrap := func(err error) error {
		return &url.Error{Op: "Get", URL: "https://example.invalid/private-path?query=secret", Err: err}
	}
	if got := classify(wrap(dns), "prepare"); got.Error != "prepare_dns" || got.Account != "" {
		t.Fatal("DNS timeout lost its category or leaked details")
	}
	if got := classify(wrap(context.Canceled), "prepare"); got.Error != "prepare" {
		t.Fatal("user cancellation reported as broken network")
	}
	root := t.TempDir()
	offline := roundTripFunc(func(req *http.Request) (*http.Response, error) { return nil, context.DeadlineExceeded })
	if got := classify(checkRuntimeConnectivity(context.Background(), root, offline), "prepare"); got.Error != "prepare_network" {
		t.Fatal("short connectivity probe became long preparation timeout")
	}
	// A negative probe is not cached, so a retry can proceed as soon as connectivity is restored.
	online := roundTripFunc(func(req *http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: 200, Body: http.NoBody}, nil
	})
	if err := checkRuntimeConnectivity(context.Background(), root, online); err != nil {
		t.Fatal(err)
	}
}

func TestAssetDialRetryScope(t *testing.T) {
	timeout := &net.DNSError{IsTimeout: true}
	temp := &net.DNSError{IsTemporary: true}
	permanent := &net.DNSError{IsNotFound: true}
	for _, tc := range []struct {
		tagged bool
		err    error
		calls  int
	}{
		{true, timeout, 2}, {true, temp, 2}, {false, timeout, 1},
		{true, permanent, 1}, {true, io.EOF, 1},
	} {
		// Check the dial context produced by net/http, not just a direct call.
		lifetime := context.Background()
		reqCtx := lifetime
		if tc.tagged {
			reqCtx = context.WithValue(lifetime, assetPreparationKey{}, lifetime)
		}
		req, _ := http.NewRequestWithContext(reqCtx, http.MethodGet, "https://example.invalid", nil)
		calls := 0
		finalErr := errors.New("injected stop after retry")
		tr := &http.Transport{DialContext: retryAssetDNS(func(ctx context.Context, network, addr string) (net.Conn, error) {
			calls++
			if calls == 1 {
				return nil, fmt.Errorf("test synthetic dial: %w", tc.err)
			}
			return nil, finalErr
		}, 0)}
		_, err := tr.RoundTrip(req)
		if calls != tc.calls || err == nil || tc.calls == 2 && !errors.Is(err, finalErr) {
			t.Fatalf("tag=%t calls=%d err=%v", tc.tagged, calls, err)
		}
		tr.CloseIdleConnections()
	}
}

func TestAssetDialRetrySuccessAndCancel(t *testing.T) {
	lifetime, cancel := context.WithCancel(context.Background())
	defer cancel()
	marker := context.WithValue(context.Background(), assetPreparationKey{}, lifetime)
	conn, peer := net.Pipe()
	defer conn.Close()
	defer peer.Close()
	calls := 0
	dial := retryAssetDNS(func(context.Context, string, string) (net.Conn, error) {
		calls++
		if calls == 1 {
			return nil, &net.DNSError{IsTimeout: true}
		}
		return conn, nil
	}, 0)
	if got, err := dial(marker, "tcp", "host:443"); got != conn || err != nil {
		t.Fatal("temporary resolution failure did not recover")
	}
	calls = 0
	dial = retryAssetDNS(func(context.Context, string, string) (net.Conn, error) {
		calls++
		cancel()
		return nil, &net.DNSError{IsTimeout: true}
	}, time.Second)
	if _, err := dial(marker, "tcp", "host:443"); !errors.Is(err, context.Canceled) || calls != 1 {
		t.Fatal("canceled preparation retried its dial")
	}
}
