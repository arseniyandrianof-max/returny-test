package appstore

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"

	storehttp "github.com/majd/ipatool/v2/pkg/http"
)

var (
	ErrReturnyCredentialsRejected = errors.New("credentials were rejected by Apple")
	ErrReturnyUnverifiedCode      = errors.New("verification code was not accepted")
)

type ReturnyTransferError struct {
	Err error
}

func (e *ReturnyTransferError) Error() string {
	if e.Err != nil {
		return e.Err.Error()
	}
	return "transfer error"
}

func (e *ReturnyTransferError) Unwrap() error {
	return e.Err
}

func ReturnyStorefrontCountry(storefront string, fetch func(storehttp.Request) (storehttp.Result[[]byte], error)) (string, error) {
	identifier := storefrontIdentifier(storefront)
	if identifier == "" {
		return "", fmt.Errorf("invalid storefront: %s", storefront)
	}

	res, err := fetch(storehttp.Request{
		URL:    "https://apps.apple.com/genre/id36",
		Method: "GET",
		Headers: map[string]string{
			"X-Apple-Store-Front": identifier + "-2,29",
		},
	})
	if err != nil {
		return "", err
	}

	var page storefrontGenrePage
	if err := json.Unmarshal(res.Data, &page); err != nil {
		return "", fmt.Errorf("failed to decode storefront response: %w", err)
	}

	for _, data := range page.StorePlatformData {
		sf := data.Meta.Storefront
		if sf.ID == identifier {
			cc := strings.ToUpper(strings.TrimSpace(sf.CountryCode))
			if len(cc) == 2 {
				return cc, nil
			}
		}
	}

	return "", fmt.Errorf("country code for storefront %s not found", storefront)
}

// contextOrBackground returns the context if non-nil, else a background context.
func contextOrBackground(ctx context.Context) context.Context {
	if ctx != nil {
		return ctx
	}
	return context.Background()
}
