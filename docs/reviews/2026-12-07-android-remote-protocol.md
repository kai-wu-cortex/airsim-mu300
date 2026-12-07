# Android Remote 协议通知：已撤销

2026-12-07（Asia/Shanghai）。用户澄清：在原有 AirSIM Standalone 主机 App 内
补回本机通话／短信 UI，不采用独立 Android Remote 客户端。

此前独立候选工作树 `android-native-dec07`／分支
`codex/android-native-communications` 的协议通知已经撤销。其删除由原任务处理，
本项目不操作该工作树，也不依赖其后续存在。

以下内容全部不再采用，不是 MU300 待办或兼容性契约：

- `capabilities.remote_client=1` 能力声明。
- `registration.airsim_remote_client=true` 专用配对路径。
- `GET /api/sms/remote` 与 opt-in 远程短信副本。
- 独立远程客户端的容量、归档期限及配对适配计划。

上一轮仅核对源码和记录文档，MU300 从未加入上述生产实现、声明能力或部署固件，
因此没有对应运行代码需要回退。本次用撤销记录替换旧适配清单，避免后续误作任务执行。

[历史 Agent 同步](2026-12-07-agent-history-sync.md) 中 SMS／SIM／IMS、通话与
Relay 重定向修复继续有效，不受本次撤销影响。本机 UI 的新需求由 AirSIM 主任务处理；
不据此修改 MU300、客户端或发布物。
