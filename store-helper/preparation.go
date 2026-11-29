package main

import (
	"context"
	"errors"
	"net"
	"net/http"
	"net/http/httptrace"
	"os"
	"path/filepath"
	"sync/atomic"
	"time"

	"github.com/majd/ipatool/v2/pkg/appstore"
)

var errPrepareConnection = errors.New("runtime download service is unreachable")

// These two layouts are the caches accepted by the pinned ipatool release.
// Presence skips only the connectivity probe. ipatool itself verifies every
// byte against its pinned digests before it uses this cache.
func hasRuntimeCache(root string) bool {
	for _, format := range []string{"v5", "v4"} {
		dir := filepath.Join(root, "ipatool", "sap", "apple-assets-macos-27-26A434-arm64-"+format)
		complete := true
		for _, file := range []string{"AppleMediaServices", "commerce", "adid", "CoreFP", "CoreFP.icxs", "fairplayd", "FairPlayIOKit"} {
			info, err := os.Stat(filepath.Join(dir, file))
			if err != nil || !info.Mode().IsRegular() || info.Size() == 0 {
				complete = false
				break
			}
		}
		if complete {
			return true
		}
	}
	return false
}

func checkRuntimeConnectivity(ctx context.Context, root string, transport http.RoundTripper) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if hasRuntimeCache(root) {
		return nil
	}
	probeCtx, cancel := context.WithTimeout(ctx, 7*time.Second)
	defer cancel()
	endpoints := []string{"https://updates.cdn-apple.com/", "https://wkms-public.apple.com/"}
	results := make(chan error, len(endpoints))
	for _, endpoint := range endpoints {
		go func() {
			// A completed HTTPS connection already proves reachability even if
			// the bare host or a proxy rejects or ignores the HEAD request.
			var connected atomic.Bool
			trace := &httptrace.ClientTrace{GotConn: func(httptrace.GotConnInfo) { connected.Store(true) }}
			req, err := http.NewRequestWithContext(httptrace.WithClientTrace(probeCtx, trace), http.MethodHead, endpoint, nil)
			if err == nil {
				var res *http.Response
				res, err = transport.RoundTrip(req) // No redirects, cookies, or credentials.
				if res != nil {
					res.Body.Close()
				}
				if connected.Load() {
					err = nil
				}
			}
			results <- err
		}()
	}
	var connectionErr error
	for range endpoints {
		if err := <-results; err != nil {
			var dns *net.DNSError
			if errors.As(err, &dns) {
				return err
			}
			connectionErr = errPrepareConnection
		}
	}
	if err := ctx.Err(); err != nil {
		return err
	}
	return connectionErr
}

type assetPreparationKey struct{}
type dialContext func(context.Context, string, string) (net.Conn, error)

// Only a failed name lookup is retried, prior to establishing any connection.
// In particular this never sends an HTTP or authentication request twice.
func retryAssetDNS(dial dialContext, pause time.Duration) dialContext {
	return func(ctx context.Context, network, address string) (net.Conn, error) {
		lifetime, _ := ctx.Value(assetPreparationKey{}).(context.Context)
		if lifetime == nil {
			return dial(ctx, network, address)
		}
		// Go detaches its dial context from the request's cancellation to
		// permit connection reuse, but preserves its values. Honor both lives.
		if err := lifetime.Err(); err != nil {
			return nil, err
		}
		ctx, cancel := context.WithCancel(ctx)
		defer cancel()
		stop := context.AfterFunc(lifetime, cancel)
		defer stop()

		conn, err := dial(ctx, network, address)
		var dns *net.DNSError
		if !errors.As(err, &dns) || dns.IsNotFound || (!dns.IsTimeout && !dns.IsTemporary) {
			return conn, err
		}
		timer := time.NewTimer(pause)
		defer timer.Stop()
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		case <-timer.C:
			if err := lifetime.Err(); err != nil {
				return nil, err
			}
			if err := ctx.Err(); err != nil {
				return nil, err
			}
			return dial(ctx, network, address)
		}
	}
}

func prepareRuntime(ctx context.Context) error {
	dir, err := os.UserCacheDir()
	if err != nil {
		return err
	}
	if err = checkRuntimeConnectivity(ctx, dir, http.DefaultTransport); err != nil {
		return err
	}
	ctx = context.WithValue(ctx, assetPreparationKey{}, ctx)
	if err := appstore.Prepare(ctx); err != nil {
		return err
	}
	return prepareNative(ctx)
}
