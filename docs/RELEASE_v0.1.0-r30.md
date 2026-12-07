# R30 · Relay 请求保护与短信回归（开发预览）

2026-12-07，基于 develop，沿用预览频道。本项目是独立集成，不是 MU300 Linux/Audio 官方发布。

## 本版变更

- **Relay HTTP 请求保护**：不再跟随 301／302／303／307／308 重定向，避免将含设备凭据的请求转发至其他地址。保留原有超时、取消与错误状态；不会因跳转隐式重发。使用自建 Relay 时应填写最终 HTTPS 地址，地址改变后按现有流程重新配对。
- **原生短信回归**：新增 22 个合成场景，覆盖原生池、E5 JSON 和兼容快照的完整正文保留、空正文／截断后恢复、稳定交付身份及合法相同正文。MU300 没有 Android 通知兜底，不把真实原生正文当作小米系统占位过滤。本版没有改动短信生产逻辑或扩大读取权限。
- **历史兼容核对**：记录通话结束与身份、SIM 列表、短信发送未确认保护、SIP／TEL 号码和信号观测时间的已包含能力与边界。未移植 Android Binder、iPhone／Watch 页面代码。已撤销的独立 Android Remote 客户端及其配对／短信接口不包含在本版。
- 延续 R29 的 SIM 列表、手动心跳和更新下载修复；系统、内核、PCM 采样率、增益及客户端保持原样。

## 验证与边界

Agent 完整 race／vet、网关 race／vet、全部 Node 回归及固定源码补丁重放用于发布验证；另检查签名一体包、源码／许可证与离线恢复附件。新增重定向回归覆盖 12 个场景，未修复版本已复现，修复后通过。

本版尚未安装到 U30 Air 做新一轮实机验收。既有手机端云自检、长期锁屏信号、跨换卡历史身份及多路云端通话的未验证边界继续保留；软件回归不代表新增硬件兼容。发布流程不拨号、不发短信、不录音，也不自动安装到设备。

详细核对见 [历史 Agent 同步](reviews/2026-12-07-agent-history-sync.md) 和 [短信适用性](reviews/2026-12-07-sms-notification-applicability.md)。

## 必须确认兼容性

**历史版本线：R16 适用于 1031 之后的 mu300-linux，R12 适用于 1031 之前的旧系统。
日期不能替代硬件、内核配置及音频 ABI 检查。**

一体包适用于 U30 Air / aarch64 / OpenWrt APK v3，非 Android APK。音频仍仅适配
`5.4.254-gb50db5b6224c`，配置 SHA-256：
`1057cb97e0d2d7f26816e8bf7841faac1153833a01d4893cdc196b75ae6356b3`。
已验证基础系统为 mu300-linux v2026.10.30.1 / OpenWrt 25.12.6。
U30L、F50、6.18.60、7.3.1 及以上内核不因本版发布而获得音频兼容保证，不绕过 ABI。

## 安装与附件

停止通话和短信任务后，在支持的设备运行：

```sh
cd /tmp
wget -O airsim-install.sh https://github.com/kai-wu-cortex/airsim-mu300/releases/download/v0.1.0-r30/install.sh
cat airsim-install.sh
sh airsim-install.sh --check
sh airsim-install.sh --install
```

LuCI 更新器需开启预览频道。保留配置与配对，系统、内核、采样率和默认 PCM 增益不变。
超过16条配对不可直接降级至 R25 或更早旧桥。

- `luci-app-airsim-0.1.0-r30.apk`：完整签名一体安装包。
- `airsim-mu300-0.1.0-r30-sources.tar.gz`：对应源码、补丁、Go vendor 和许可证。
- `airsim-mu300-0.1.0-r30-recovery.tar.gz`：17 项固定构建/音频恢复输入，普通升级无需下载。
- 安装器、公钥、`SHA256SUMS` 与校验清单签名。

恢复附件不要直接解到设备根目录，按 [离线恢复说明](OFFLINE_RECOVERY.md) 校验恢复。
不含完整系统、工具链或 Docker 镜像，不宣称全系统封闭构建。固定公开 DSP 备用文件
沿用维护者既有发布决定，其许可未明确，项目许可证不覆盖，见 [来源记录](DSP_FIRMWARE_PROVENANCE.md)。
保留上游署名，不包含用户设备数据、号码、短信、录音或签名私钥。

公钥 SHA-256：`0ce703e76ea4b702194c54b90534d7127874bb38ecda17f7ed6b1add2d2cf1de`。
