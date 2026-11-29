//go:build !darwin

package main

import "context"

func prepareNative(context.Context) error { return nil }
