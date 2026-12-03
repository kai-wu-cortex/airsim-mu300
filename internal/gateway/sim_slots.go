package gateway

import (
	"encoding/json"
	"time"
)

// Forward only the native current-SIM roster from our loopback Agent. Absence
// is distinct from [] (confirmed unavailable). Never refresh observation time.
func validMU300SIMSlots(raw json.RawMessage, now time.Time) json.RawMessage {
	if len(raw) == 0 || len(raw) > 4096 || string(raw) == "null" {
		return nil
	}
	type signal struct {
		Level    *int  `json:"level"`
		Observed int64 `json:"observed_at_ms"`
	}
	type slot struct {
		ID      string  `json:"id"`
		Label   string  `json:"label"`
		Number  string  `json:"number,omitempty"`
		Carrier string  `json:"carrier_name,omitempty"`
		Default bool    `json:"default"`
		Voice   bool    `json:"is_default_voice"`
		SMS     bool    `json:"is_default_sms"`
		Signal  *signal `json:"signal,omitempty"`
	}
	var slots []slot
	if json.Unmarshal(raw, &slots) != nil || slots == nil || len(slots) > 1 {
		return nil
	}
	for i := range slots {
		s := &slots[i]
		if s.ID != "0" || s.Label == "" || len(s.Label) > 128 || len(s.Number) > 64 || len(s.Carrier) > 128 {
			return nil
		}
		if v := s.Signal; v != nil && (v.Level == nil || *v.Level < 0 || *v.Level > 4 || v.Observed <= 0 || v.Observed > now.UnixMilli() || now.UnixMilli()-v.Observed >= 300000) {
			s.Signal = nil
		}
	}
	result, err := json.Marshal(slots)
	if err != nil {
		return nil
	}
	return result
}
