package main

import (
	"context"
	"crypto/sha256"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/majd/ipatool/v2/pkg/appstore"
)

//go:embed catalog.json
var catalogJSON []byte

var catalogKey = regexp.MustCompile(`^[a-z][a-z0-9-]*$`)

var probeIDs = func() map[string]int64 {
	ids, err := catalogIDs(catalogJSON)
	if err != nil {
		panic(err)
	}
	return ids
}()

func catalogIDs(data []byte) (map[string]int64, error) {
	var groups []struct {
		Key, Title, Aliases string
		Releases            []struct{ ID, Title, Aliases string }
	}
	if err := json.Unmarshal(data, &groups); err != nil || len(groups) == 0 {
		return nil, errors.New("invalid bundled catalog")
	}
	ids := make(map[string]int64)
	keys := make(map[string]bool)
	for _, group := range groups {
		if !catalogKey.MatchString(group.Key) || keys[group.Key] || strings.TrimSpace(group.Title) == "" || len(group.Releases) == 0 {
			return nil, errors.New("invalid or duplicate bundled catalog group")
		}
		keys[group.Key] = true
		for _, release := range group.Releases {
			id, err := strconv.ParseInt(release.ID, 10, 64)
			if err != nil || id <= 0 || release.ID != strconv.FormatInt(id, 10) || ids[release.ID] != 0 || strings.TrimSpace(release.Title) == "" {
				return nil, errors.New("invalid or duplicate bundled catalog release")
			}
			ids[release.ID] = id
		}
	}
	return ids, nil
}

func catalogFingerprint() string {
	ids := slices.Sorted(maps.Keys(probeIDs))
	return fmt.Sprintf("%x", sha256.Sum256([]byte(strings.Join(ids, "\n"))))
}

func (s *session) probe(req request) response {
	id := probeIDs[req.ID]
	if id == 0 || req != (request{Op: "probe", ID: req.ID}) {
		return failure("input")
	}
	if result := s.checkRecoveryID(req.ID, false); result.Error != "" {
		return result
	}
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	out, err := s.store.Download(appstore.DownloadInput{
		Context: ctx, Account: s.account, App: appstore.App{ID: id},
		Platform: appstore.PlatformIPhone, ReturnyCheckOffer: true,
	})
	if err != nil {
		return classify(err, "probe")
	}
	return response{Available: true, Version: out.ReturnyVersion}
}
