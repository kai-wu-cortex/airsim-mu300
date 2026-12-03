package main

import (
	"context"
	"errors"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

type updateTransport func(*http.Request) (*http.Response, error)

func (f updateTransport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

type interruptedUpdateBody struct{ io.Reader }

func (r interruptedUpdateBody) Read(b []byte) (int, error) {
	n, err := r.Reader.Read(b)
	if err == io.EOF {
		err = io.ErrUnexpectedEOF
	}
	return n, err
}

func TestUpdateDownloadRetriesAndBounds(t *testing.T) {
	for _, tc := range []struct {
		name     string
		attempts int
		message  string
	}{
		{"exact-limit", 1, ""},
		{"unknown-length", 1, ""},
		{"truncated-then-success", 2, ""},
		{"truncated", 3, "连接中断"},
		{"short-length", 3, "下载不完整"},
		{"timeout", 3, "下载超时"},
		{"network", 3, "连接中断"},
		{"busy-then-success", 2, ""},
		{"rate-limited", 3, "HTTP 429"},
		{"not-found", 1, "HTTP 404"},
		{"forbidden", 1, "HTTP 403"},
		{"declared-oversize", 1, "超出下载限制"},
		{"streamed-oversize", 1, "超出下载限制"},
		{"empty", 1, "空文件"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			calls := 0
			client := updateDownloadClient()
			client.Transport = updateTransport(func(r *http.Request) (*http.Response, error) {
				calls++
				if r.Method != "GET" || r.Header.Get("Accept-Encoding") != "identity" || r.Header.Get("Range") != "" {
					t.Fatal("must restart an unencoded, read-only download")
				}
				resp := &http.Response{StatusCode: 200, Header: make(http.Header), ContentLength: 4, Body: io.NopCloser(strings.NewReader("test")), Request: r}
				switch tc.name {
				case "unknown-length":
					resp.ContentLength = -1
				case "truncated-then-success", "truncated":
					if calls == 1 || tc.name == "truncated" {
						resp.Body = io.NopCloser(interruptedUpdateBody{strings.NewReader("te")})
					}
				case "short-length":
					resp.Body = io.NopCloser(strings.NewReader("te"))
				case "timeout":
					return nil, context.DeadlineExceeded
				case "network":
					return nil, errors.New("private signed URL SECRET")
				case "busy-then-success":
					if calls == 1 {
						resp.StatusCode = 503
					}
				case "rate-limited":
					resp.StatusCode = 429
				case "not-found":
					resp.StatusCode = 404
				case "forbidden":
					resp.StatusCode = 403
				case "declared-oversize":
					resp.ContentLength = 5
				case "streamed-oversize":
					resp.ContentLength = -1
					resp.Body = io.NopCloser(strings.NewReader("testEXCESS"))
				case "empty":
					resp.ContentLength = 0
					resp.Body = io.NopCloser(strings.NewReader(""))
				}
				return resp, nil
			})
			path := filepath.Join(t.TempDir(), "pkg.apk")
			err := downloadUpdateWithClient(context.Background(), client, "https://github.com/owner/repo/file?SECRET", path, 4, 0)
			if calls != tc.attempts {
				t.Fatalf("attempts: %d, want %d", calls, tc.attempts)
			}
			if tc.message == "" {
				b, readErr := os.ReadFile(path)
				if err != nil || readErr != nil || string(b) != "test" {
					t.Fatalf("download %q: %v / %v", b, err, readErr)
				}
			} else {
				if err == nil || !strings.Contains(err.Error(), tc.message) || !strings.Contains(err.Error(), "pkg.apk") || strings.Contains(err.Error(), "SECRET") {
					t.Fatalf("unexpected error: %v", err)
				}
				if _, statErr := os.Stat(path); !os.IsNotExist(statErr) {
					t.Fatal("failed download left partial file")
				}
			}
		})
	}
}

func TestUpdateDownloadCancellationAndExistingFile(t *testing.T) {
	for _, mode := range []string{"canceled", "cancel-in-backoff", "existing", "bad-limit"} {
		t.Run(mode, func(t *testing.T) {
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			calls := 0
			client := updateDownloadClient()
			client.Transport = updateTransport(func(r *http.Request) (*http.Response, error) {
				calls++
				if mode == "cancel-in-backoff" {
					cancel()
					return nil, errors.New("offline")
				}
				return &http.Response{StatusCode: 200, ContentLength: 4, Body: io.NopCloser(strings.NewReader("test")), Header: make(http.Header)}, nil
			})
			path := filepath.Join(t.TempDir(), "pkg.apk")
			limit := int64(4)
			if mode == "existing" {
				if err := os.WriteFile(path, []byte("keep"), 0600); err != nil {
					t.Fatal(err)
				}
			}
			if mode == "canceled" {
				cancel()
			}
			if mode == "bad-limit" {
				limit = 65 << 20
			}
			err := downloadUpdateWithClient(ctx, client, "https://github.com/owner/repo/file", path, limit, time.Hour)
			if err == nil || calls > 1 {
				t.Fatalf("unexpected success/retry %v %d", err, calls)
			}
			if (mode == "bad-limit" || mode == "canceled") && calls != 0 {
				t.Fatal("unexpected network request")
			}
			if mode == "existing" {
				b, _ := os.ReadFile(path)
				if string(b) != "keep" || !strings.Contains(err.Error(), "临时文件") {
					t.Fatal("clobbered existing file", err)
				}
			}
		})
	}
}

func TestUpdateDownloadRedirectPolicySurvivesRetries(t *testing.T) {
	for _, target := range []string{"https://release-assets.githubusercontent.com/pkg?SECRET", "https://evil.test/pkg?SECRET", "http://github.com/pkg"} {
		calls := 0
		client := updateDownloadClient()
		client.Transport = updateTransport(func(r *http.Request) (*http.Response, error) {
			calls++
			if calls == 1 {
				return &http.Response{StatusCode: 302, Header: http.Header{"Location": []string{target}}, Body: io.NopCloser(strings.NewReader("")), Request: r}, nil
			}
			return &http.Response{StatusCode: 200, Header: make(http.Header), ContentLength: 4, Body: io.NopCloser(strings.NewReader("test")), Request: r}, nil
		})
		err := downloadUpdateWithClient(context.Background(), client, "https://github.com/owner/repo/file", filepath.Join(t.TempDir(), "pkg.apk"), 4, 0)
		allowed := strings.HasPrefix(target, "https://release-assets.")
		if allowed && (err != nil || calls != 2) {
			t.Fatal("valid CDN redirect failed", err)
		}
		if !allowed && (err == nil || calls != 1 || strings.Contains(err.Error(), "SECRET")) {
			t.Fatal("unsafe redirect retried or followed", err)
		}
	}
}
