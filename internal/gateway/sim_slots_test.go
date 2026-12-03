package gateway

import (
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"
	"testing"
	"time"
)

func TestSIMSlotsAcrossAuthenticatedHealth(t *testing.T) {
	g, _ := New(t.TempDir()+"/keys", "test-agent")
	key := []byte(strings.Repeat("k", 32))
	// Use the existing authenticated health fixture pattern.
	g.keys = []string{base64.RawURLEncoding.EncodeToString(key)}
	at := time.Now().Add(-20 * time.Second).UnixMilli()
	raw := fmt.Sprintf(`[{"id":"0","label":"MU300 current SIM","signal":{"level":2,"observed_at_ms":%d}}]`, at)
	g.client = &http.Client{Transport: roundTripFunc(func(r *http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"ok":true,"runtime_profile":"mu300-openwrt","canonical_call_ids":true,"sim_slots":` + raw + `}`)), Header: make(http.Header)}, nil
	})}
	w := signed(g, "/v1/health", "sim-test-nonce", key)
	var body struct {
		Slots []struct {
			ID     string `json:"id"`
			Signal struct {
				Level int   `json:"level"`
				At    int64 `json:"observed_at_ms"`
			} `json:"signal"`
		} `json:"sim_slots"`
	}
	if w.Code != 200 || json.Unmarshal(w.Body.Bytes(), &body) != nil || len(body.Slots) != 1 || body.Slots[0].Signal.At != at || body.Slots[0].Signal.Level != 2 {
		t.Fatal("authenticated roster lost")
	}
}

func TestSIMRosterOptionalMetadataValidation(t *testing.T) {
	now := time.Now()
	for _, raw := range []string{`null`, `{}`, `[{"id":"1","label":"wrong account"}]`, `[{"id":"0","label":"a"},{"id":"0","label":"b"}]`} {
		if validMU300SIMSlots(json.RawMessage(raw), now) != nil {
			t.Fatal("invalid roster accepted")
		}
	}
	if string(validMU300SIMSlots(json.RawMessage(`[]`), now)) != "[]" {
		t.Fatal("clear roster omitted")
	}
	raw := fmt.Sprintf(`[{"id":"0","label":"SIM","signal":{"level":4,"observed_at_ms":%d}}]`, now.Add(-301*time.Second).UnixMilli())
	got := validMU300SIMSlots(json.RawMessage(raw), now)
	if len(got) == 0 || strings.Contains(string(got), `"signal"`) {
		t.Fatal("expired sample retained or roster lost")
	}
}
