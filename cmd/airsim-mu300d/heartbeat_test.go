package main

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestHeartbeatManagementReportsOnlyConfirmedAcceptance(t *testing.T) {
	for _, tc := range []struct {
		status int
		body   string
		ok     bool
	}{
		{200, `{"ok":true}`, true}, {502, `{"ok":false,"code":"relay_auth_failed","secret":"private"}`, false},
		{200, `{"ok":false}`, false}, {500, `{"ok":true}`, false}, {200, `invalid`, false},
	} {
		calls := 0
		d := &daemon{client: &http.Client{Transport: callTransport(func(r *http.Request) (*http.Response, error) {
			calls++
			if r.Method != "POST" || r.URL.String() != "http://127.0.0.1:8575/api/push/heartbeat" {
				t.Fatal("wrong route")
			}
			return &http.Response{StatusCode: tc.status, Body: io.NopCloser(strings.NewReader(tc.body))}, nil
		})}}
		w := httptest.NewRecorder()
		d.sendHeartbeat(w, httptest.NewRequest("GET", "/cloud/heartbeat", nil))
		if calls != 0 {
			t.Fatal("GET mutated")
		}
		w = httptest.NewRecorder()
		d.sendHeartbeat(w, httptest.NewRequest("POST", "/cloud/heartbeat", nil))
		var out struct {
			OK    bool
			Error string
		}
		if json.Unmarshal(w.Body.Bytes(), &out) != nil || out.OK != tc.ok || calls != 1 || strings.Contains(w.Body.String(), "private") {
			t.Fatal("unconfirmed or sensitive result")
		}
	}
}
