package main

import (
	"context"
	"time"

	"github.com/majd/ipatool/v2/pkg/appstore"
)

func prepareNative(ctx context.Context) error {
	// Keep ipatool's own network deadlines for fetching and validating the
	// pinned library. The shorter deadline below covers only local startup.
	if err := appstore.ReturnyCacheNative(ctx); err != nil {
		return err
	}
	return waitForNative(ctx, 20*time.Second, appstore.ReturnyCheckNative)
}
