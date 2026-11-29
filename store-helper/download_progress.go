package main

import (
	"fmt"
	"io"
	"os"
	"time"

	"github.com/schollz/progressbar/v3"
)

// ipatool counts bytes from every range once and resets its counter on retries.
// Sample it outside the copy loop. The private sidecar contains only two integers.
func downloadProgress(path string) (*progressbar.ProgressBar, func()) {
	bar := progressbar.NewOptions64(-1, progressbar.OptionSetWriter(io.Discard), progressbar.OptionSetSpinnerChangeInterval(0))
	stop, done := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(done)
		ticker := time.NewTicker(500 * time.Millisecond)
		defer ticker.Stop()
		var last string
		for {
			select {
			case <-stop:
				return
			case <-ticker.C:
				state := bar.State()
				received := int64(state.CurrentBytes)
				if state.Max <= 0 && received == 0 {
					continue
				}
				value := fmt.Sprintf("%d %d\n", received, state.Max)
				if value != last && writeProgress(path, value) == nil {
					last = value
				}
			}
		}
	}()
	return bar, func() { close(stop); <-done }
}

func writeProgress(path, value string) error {
	tmp := path + ".new"
	f, err := os.OpenFile(tmp, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	defer os.Remove(tmp)
	_, err = io.WriteString(f, value)
	closeErr := f.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	return os.Rename(tmp, path)
}
