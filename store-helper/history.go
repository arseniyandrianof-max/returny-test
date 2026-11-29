package main

import (
	"context"
	"errors"
	"slices"
	"strconv"
	"time"

	"github.com/majd/ipatool/v2/pkg/appstore"
)

type listing struct {
	ID        string              `json:"id"`
	Name      string              `json:"name"`
	BundleID  string              `json:"bundle_id"`
	Platforms []appstore.Platform `json:"platforms"`
	Purchased string              `json:"purchased,omitempty"`
}

func (s *session) purchasePage(page int) response {
	if page < 1 || page > 1_000_000 {
		return failure("input")
	}

	// The helper belongs to a single signed-in account. Page 1 refreshes the
	// snapshot. Later IPC pages read the same successful result, including an
	// empty one. No library data is persisted after the helper exits.
	if page == 1 || s.history == nil {
		ctx, cancel := context.WithTimeout(context.Background(), 75*time.Second)
		defer cancel()
		owned, err := s.store.OwnedApps(appstore.OwnedAppsInput{
			Account: s.account, ReturnyAll: true, ReturnyContext: ctx,
		})
		if err != nil {
			if errors.Is(err, context.DeadlineExceeded) || ctx.Err() == context.DeadlineExceeded {
				return failure("history_timeout")
			}
			return classify(err, "history")
		}
		if len(owned.Results) != owned.TotalCount {
			return failure("history")
		}
		fresh := make([]listing, 0, len(owned.Results))
		ids := make([]string, 0, len(owned.Results))
		for _, app := range owned.Results {
			if len(app.Platforms) > 0 && !slices.Contains(app.Platforms, appstore.PlatformIPhone) &&
				!slices.Contains(app.Platforms, appstore.PlatformUnknown) {
				continue
			}
			row := listing{
				ID: strconv.FormatInt(app.ID, 10), Name: app.Name, BundleID: app.BundleID,
				Platforms: app.Platforms,
			}
			if len(row.Platforms) == 0 {
				row.Platforms = []appstore.Platform{appstore.PlatformUnknown}
			}
			if !app.PurchaseDate.IsZero() {
				row.Purchased = app.PurchaseDate.UTC().Format(time.DateOnly)
			}
			fresh = append(fresh, row)
			ids = append(ids, row.ID)
		}
		checkCtx, stop := context.WithTimeout(context.Background(), 75*time.Second)
		defer stop()
		missing, err := s.listings.missing(checkCtx, s.account.StoreFront, ids, false)
		if err != nil {
			return failure("listing_unknown")
		}
		s.history = slices.DeleteFunc(fresh, func(app listing) bool { return !missing[app.ID] })
	}

	const batchSize = 100
	total := len(s.history)
	start := min((page-1)*batchSize, total)
	end := min(start+batchSize, total)
	return response{Total: total, Apps: s.history[start:end]}
}
