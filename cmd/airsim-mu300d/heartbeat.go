package main

import (
	"encoding/json"
	"io"
	"net/http"
)

func heartbeatMessage(code string) string {
	switch code {
	case "busy":
		return "心跳正在发送或操作过于频繁，请稍后重试。"
	case "cloud_disabled":
		return "云端通信未启用或被管理策略阻止，请检查连接模式和配对设置。"
	case "pairing_required":
		return "云端配对资料不完整，请在 AirSIM 中完成云端配对后重试。"
	case "relay_auth_failed":
		return "Relay 拒绝了配对凭据，请核对 Relay 地址并重新完成云端配对。"
	case "relay_rejected":
		return "Relay 未接受心跳，请检查 Relay 版本与服务状态。"
	case "timeout":
		return "心跳请求超时，结果未确认；请刷新客户端自检，不会自动重试。"
	case "relay_unreachable":
		return "未能确认 Relay 收到心跳，请检查设备网络和 Relay 地址。"
	default:
		return "Agent 未确认心跳发送结果，请确认已升级并启动服务。"
	}
}

func (d *daemon) sendHeartbeat(w http.ResponseWriter, r *http.Request) {
	if !method(w, r, http.MethodPost) {
		return
	}
	req, _ := http.NewRequestWithContext(r.Context(), http.MethodPost, "http://127.0.0.1:8575/api/push/heartbeat", nil)
	resp, err := d.client.Do(req)
	if err != nil {
		write(w, 200, map[string]any{"ok": false, "error": "无法连接 Agent 或请求超时，发送结果未确认，请刷新自检。"})
		return
	}
	defer resp.Body.Close()
	var result struct {
		OK   bool   `json:"ok"`
		Code string `json:"code"`
	}
	if json.NewDecoder(io.LimitReader(resp.Body, 4096)).Decode(&result) != nil || resp.StatusCode != http.StatusOK || !result.OK {
		write(w, 200, map[string]any{"ok": false, "error": heartbeatMessage(result.Code)})
		return
	}
	write(w, 200, map[string]any{"ok": true, "message": "Relay 已接受心跳，请回到 AirSIM 刷新云端自检。"})
}
