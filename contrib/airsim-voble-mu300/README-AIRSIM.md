# AirSIM VoBLE 网关配件包

这是 AirSIM 的可选 VoBLE 配件，放在 AirSIM-mu300 仓库中，但**不随默认安装器安装**。
它让 U30 Air 以 AirSIM VoBLE 服务端身份出现在 iPhone AirSIM 中，提供控制通道和
加密 G.711 通话音频；与 Wi-Fi、Relay 和云端注册独立。

## 功能

- 官方 AirSIM VoBLE GATT 服务/特征 UUID；
- X25519、HKDF、六位 SAS、重连标签与 AES-256-GCM 媒体密钥；
- 认证控制消息、`device_info` / `ping`；
- 与 U30 AirSIM Agent 的 `/api/calls/*`、本地 PCM（`127.0.0.1:7580`）桥接；
- AirSIM 通话状态事件和 G.711 媒体流；
- 与 `contrib/mu300-bluetooth-luci` 的 BLE 电池服务和 HFP 守护共存。

## 安装

本目录是独立组件，不随 AirSIM 安装器部署。按本目录 `README.md` 的安装步骤操作，
或在 U30 Air 上把本目录中的安装文件复制到设备后执行 `sh install.sh`。

依赖 U30 Air 上已安装 AirSIM Agent、Python 3、dbus-fast、cryptography、codecs 和 idna。
安装要求 `/mnt/mu300-disk/extra/airsim/data/agent-id` 已存在。

## 边界

- 真实 iPhone 通话和音频验证仍以主 README 的记录为准；
- 接听后 iPhone 音频继续走 BLE 音频或 VoWLAN，不依赖 U30 HFP SCO 桥接；
- 完整实现和测试文件随本目录提供；服务不会自动改变 AirSIM 默认音频路由。
- 上游独立仓库：<https://github.com/LittleNineTails/airsim-voble-mu300>
