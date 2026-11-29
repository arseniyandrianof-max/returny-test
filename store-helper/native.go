package main

import (
	"context"
	"errors"
	"strings"
	"time"
)

var (
	errNativeWait    = errors.New("native runtime did not finish loading")
	errNativeBlocked = errors.New("system policy denied native runtime")
	errNativeLoad    = errors.New("could not initialize native runtime")
)

// Some macOS security prompts block dlopen inside the OS. Use a deadline on
// the caller as well as on the worker, which can only observe cancellation
// after dlopen returns. The command loop exits the process after a timeout.
func waitForNative(ctx context.Context, limit time.Duration, open func(context.Context) error) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	ctx, cancel := context.WithTimeoutCause(ctx, limit, errNativeWait)
	defer cancel()
	result := make(chan error, 1)
	go func() { result <- open(ctx) }()
	select {
	case <-ctx.Done():
		return context.Cause(ctx)
	case err := <-result:
		if cause := context.Cause(ctx); cause != nil {
			return cause
		}
		if err == nil {
			return nil
		}
		if strings.Contains(strings.ToLower(err.Error()), "library load disallowed by system policy") {
			return errNativeBlocked
		}
		return errNativeLoad
	}
}
