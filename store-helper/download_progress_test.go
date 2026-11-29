package main

import (
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"testing"
	"testing/synctest"
	"time"
)

func TestDownloadSnapshotsTrackBytesAndRestart(t *testing.T) {
	path := filepath.Join(t.TempDir(), "download.ipa.progress")
	synctest.Test(t, func(t *testing.T) {
		bar, stop := downloadProgress(path)
		defer stop()
		synctest.Wait()
		tick := func() { time.Sleep(500 * time.Millisecond); synctest.Wait() }
		tick()
		if _, err := os.Stat(path); !errors.Is(err, fs.ErrNotExist) {
			t.Fatalf("progress before transfer: %v", err)
		}
		bar.ChangeMax64(100)
		for _, step := range []struct {
			count    int64
			snapshot string
		}{{75, "75 100\n"}, {12, "12 100\n"}} {
			if err := bar.Set64(step.count); err != nil {
				t.Fatal(err)
			}
			tick()
			result, err := os.ReadFile(path)
			if err != nil || string(result) != step.snapshot {
				t.Fatalf("snapshot: %q, %v", result, err)
			}
		}
	})
}
