package main

import (
	"bytes"
	"context"
	"errors"
	"strings"
	"testing"
	"time"
)

func TestBlockedOSLoadReturnsWithoutWaitingForForeignCall(t *testing.T) {
	release := make(chan struct{})
	finished := make(chan struct{})
	err := waitForNative(context.Background(), time.Millisecond, func(context.Context) error {
		defer close(finished)
		<-release // An OS loader may ignore context cancellation.
		return nil
	})
	close(release)
	<-finished
	if got := classify(err, "prepare").Error; got != "runtime_wait" {
		t.Fatalf("blocked load returned %q", got)
	}
}

func TestNativeWorkerDoesNotAcceptAnotherRequestAfterSystemWait(t *testing.T) {
	s := session{prepare: func(context.Context) error { return errNativeWait }}
	var out bytes.Buffer
	serve(&s, strings.NewReader("{\"op\":\"prepare\"}\n{\"op\":\"prepare\"}\n"), &out)
	if out.String() != "{\"error\":\"runtime_wait\"}\n" || s.prepared {
		t.Fatal("timed out native process stayed available or reported success")
	}
}

func TestNativeLoadCategories(t *testing.T) {
	for _, test := range []struct{ message, code string }{
		{"load Unicorn: /private/user/file: library load disallowed by system policy", "runtime_blocked"},
		{"load Unicorn: /private/user/file: invalid code signature", "runtime_load"},
		{"create arm64 emulator: unknown failure", "runtime_load"},
	} {
		err := waitForNative(context.Background(), time.Second, func(context.Context) error {
			return errors.New(test.message)
		})
		if got := classify(err, "prepare").Error; got != test.code {
			t.Fatalf("got %q, want %q", got, test.code)
		}
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := waitForNative(ctx, time.Minute, func(context.Context) error { return nil }); !errors.Is(err, context.Canceled) {
		t.Fatalf("canceled caller got %v", err)
	}
	if err := waitForNative(context.Background(), time.Second, func(context.Context) error { return nil }); err != nil {
		t.Fatalf("healthy runtime: %v", err)
	}
}
