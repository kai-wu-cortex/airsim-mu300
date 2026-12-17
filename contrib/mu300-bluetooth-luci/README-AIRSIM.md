# AirSIM 蓝牙配件包

这是 AirSIM 的可选蓝牙配件包，独立于 AirSIM 默认安装器和现有蓝牙页。它把
U30 Air 的 HFP 客户端、BLE 电池服务、Android Bluetooth PAN 共享、自动授权代理
和 AirSIM 通话期间的 HFP 保护集中到一个 LuCI 应用。

## 与 AirSIM 的关系

- AirSIM 自带的“蓝牙”页继续负责控制器电源、扫描、配对、连接和移除。
- 本配件包安装后额外提供 **服务 → MU300 蓝牙** 页面，不替换 AirSIM 自带页面。
- `airsim-hfp-guard` 会在本机 AirSIM 通话处于 active 时暂停 HFP，通话结束后恢复；
  这避免 iOS 把 AirSIM 通话音频路由到 U30 的 HFP（当前 AirSIM 没有把 HFP SCO
  音频桥接到 PCM 音频链）。
- HFP 守护读取 AirSIM Agent 的本地状态：
  `http://127.0.0.1:8575/api/calls/status`。改动 AirSIM 的本地 API 端口时，
  需要同步更新 `usr/libexec/airsim-hfp-guard`。

## 功能

- HFP 客户端主动连接已配对手机，支持 Apple HFP 电池上报；
- BLE Battery Service（0x180F），包括 Battery Level / Battery Level Status；
- Android Bluetooth NAP 共享（U30 → 手机）；
- BlueZ `NoInputNoOutput` 自动授权代理，处理 PAN 服务授权；
- 带倒计时的限时配对窗口、已配对设备卡片、实时 BNEP 吞吐；
- AirSIM 通话期间暂停 HFP 的保护服务。

## 安装

本目录是独立组件，不随 AirSIM 安装器部署。把目录复制到 U30 Air 后执行：

```sh
sh install.sh
```

它要求当前系统已有可工作的 BlueZ 5.83、内核 BNEP、dbus，以及
`mu300.common`（蓝牙页面沿用电池插件的公共卡片样式）。安装前请先结束 AirSIM
通话；安装脚本会重启蓝牙服务并保存原 `bluetoothd` 初始化脚本。卸载：

```sh
sh uninstall.sh
```

## 边界

- 本配件包提供蓝牙 PAN 共享，不实现手机 → U30 的 PANU 借网；两者角色互斥。
- HFP 只解决了连接和电池；SCO 音频没有桥接到 AirSIM PCM。
- Android Bluetooth PAN 的端到端测试记录见本目录主 README。
- 配件包沿用 MIT 许可证；AirSIM 仓库其他组件仍按各自许可证分发。

上游独立仓库：<https://github.com/LittleNineTails/mu300-bluetooth-luci>
