# Android 短信通知修复：MU300 适用性与回归

2026-12-07。基于本项目 develop / R29 `e2ea695`，在独立 worktree 的
`codex/mu300-sms-integrity` 分支核对并补测试。AirSIM develop 只读参考 HEAD
`6f397a6` 及其未提交短信修复；没有修改客户端、Relay、系统或通话/PCM 代码。

## 本轮结论

小米通知中的“收到敏感短信”来自 Android 通知兜底，而 MU300 不使用该链路。
不能把 Android 的通知占位过滤器复制到原生短信解析器，否则真实正文恰好为相同
文字时会丢失短信。本轮没有发现需要移植到 MU300 的同类生产逻辑缺陷，只增加
可重放的回归测试及本记录。无需因本轮核对重新构建或安装设备插件；已发布的 R29
未被替换，也没有发起真实短信、电话或设备操作。

核对源为 AirSIM 的 `docs/fixes/2026-12-07-xiaomi-redacted-sms-notification.md`
及 `android/phone-control-app/src/com/airsim/phonecontrol/` 中
`SMSNotificationFallback.java`、`SMSNotificationRecovery.java`、
`SmsNotificationListenerService.java`、`SMSInboxScanner.java`。

## 设备端代码证据

以下文件均来自本仓库固定源码加 `patches/AirSIM-mu300.patch` 后的
`module/module-agent/`，不是对上游工作树的修改。

| 路径与函数 | 当前行为 | 与本轮 Android 修复的关系 |
| --- | --- | --- |
| `main.go` 初始化及 `smsPollLoop` | MU300 启动专用 `mu300SMSPollLoop`，通用 AT 短信循环对 MU300 直接返回 | 没有 Android NotificationListener／EXTRA_TEXT 来源 |
| `mu300_sms_source.go: selectSource` | 优先原生目录，再原生 E5 JSON，最后私有兼容完整快照 | 单次只选择一个来源，不并行接收通知副本 |
| `mu300_sms.go: parseMU300PoolMessage` | 检查 UTF-8、非空字节长度、完整正文与结束换行；按声明字节数保留原文 | 不过滤验证码、银行、敏感字样，也不截短正文 |
| `mu300_sms_native_json.go: parseMU300NativeJSON` | 仅支持当前单卡、完整 received 条目；receiving 分片不发布，空正文拒绝 | 不把未完成分片当完整短信；原生 text 不经过通知过滤 |
| `mu300_sms_source.go: parseMU300CompatSnapshot` | 要求 complete、完整数组、新鲜时间与逐条字节长度一致 | 拒绝损坏／不完整快照，不猜测或生成正文 |
| `mu300_sms.go: mu300RefreshSMS` | 读取失败仅记录错误，保留 pending、seen 和确认状态；之后的成功扫描恢复 | 已有补读，不需要添加 Android 的 0/2/10 秒通知触发任务 |
| `mu300_sms.go: mu300SMSPollLoop` | 单实例互斥，每约 3 秒重新扫描现有存储；每次最多 10000 条／16 MiB | 单次读取有界；持续轮询不等于仅重试三次，不执行 AT 采集或启动厂商脚本 |
| `mu300_sms.go: mu300AckSMS` | 稳定 delivery_id，确认原子持久化，重启仍去重；不改原生库 | 不按号码＋正文＋近似时间合并不同原生短信 |
| `sms.go: smsList` | 来源读取错误返回 503，保留内部待交付记录，不返回伪造成功的空收件箱 | 来源恢复后同一消息身份继续交付 |

原生池与兼容快照 ID 使用原生 ID、来源字段、持久时间和正文；E5 JSON 另包含
其真实 SIM identity。传统原生池没有可验证的物理 SIM identity，不能宣称已具备
Android 双卡通知关联或跨物理卡身份迁移能力，也不会凭账户 `0` 伪造物理卡槽。
完整 JSON 若被生产者错误标记 received/complete，却已丢失正文尾部，Agent 不能
凭现有字段还原缺失内容；本次没有故障固件或系统通知原始数据可验证此类生产者问题。

## 历史同步核对

范围是本次可定位的短信、SIM、信号相关修复，不代表已移植 AirSIM 全部历史改动。

| 修复 | MU300 状态 |
| --- | --- |
| PR32 `82bd5f6`：短信 producer Agent 身份与自动注册保留 | R29 已包含：`incomingSMSPushEvent.AgentID`、配对身份保留及 `mu300_sms_identity_test.go` 的身份／恢复／SIM 测试 |
| PR56 及 `28c9e37` / `188f150` / `6f397a6`：Android 通知与原生收件箱双来源关联、迟到元数据及跨 SIM 冲突别名 | Android 专用持久关联账本；MU300 无并行通知副本。原生消息不按正文／时间猜测合并，不机械移植 |
| 11 月 Root／Shizuku 逐段发送回执、异常后禁止跨通道重发 | Android API/Binder 专用；MU300 已使用原生命令成功退出＋精确回执、发送持久栅栏、不失败换工具／自动重发。由既有 SMS 回归覆盖 |
| 12 月 Redmi 完整 Telecom 账户匹配、特权 slot_index 查询 | Android 专用权限路径，不适用于 Linux；MU300 保留真实可确认的当前账户 `0`，不生成虚假物理卡槽 |
| 12 月未知 SIM 展示及 11 月通话中收起页面查看短信 | iOS 展示修复，不能通过移植插件 Agent 代码实现；本轮不改客户端 |
| `bcbe378` 中真实 signal_observed_at_ms 和精确 Relay 状态通知识别 | R29 已包含相应逻辑，并已有厂商 RSRP 原生时间、SIM 列表及手动心跳扩展 |

### 仍存在的历史边界

- README 所列 PR33 通用通知转发仍未接入；它不属于原生短信修复，不因本次核对变为完成。
- 没有原生池、E5 JSON 或已审查完整快照的固件，仍需明确其接收接口；不擅自启动
  `smspool.uc` 或扫描 SIM，见 [短信兼容说明](../SMS_COMPAT_SNAPSHOT.md)。
- 手机实际短信同步、SIM 自检、长期锁屏显示等原有实机未验收项继续保留。

## 本轮测试

新增 `module/module-agent/mu300_sms_content_test.go`，只作为补丁中的测试文件：

- 15 个正文保留场景：三种来源 × 精确中文占位文字、英文占位文字、测试验证码正文、
  带空白/换行/Unicode 的正文、较长完整正文。检查 HTTP 返回、反复补读身份稳定、
  确认后重启不重复、原始文件字节不变。
- 6 个故障恢复场景：三种来源 × 截断／空正文。反复读取失败保留 pending/seen，
  HTTP 返回 503，完整文件原子替换后按原 ID 恢复。
- 1 个合法重复正文场景：相同发件标识、时间与正文的两条独立原生 ID 仍分别交付，
  确认其中一条不会抹去另一条。

仅使用合成 fixture；收件测试明确禁止调制解调器命令和发送操作。
定向 22 场景 race 回归通过；完整隔离 Agent 的 `go test -mod=vendor -race ./...`、
`go vet -mod=vendor ./...` 通过；70 文件固定源码补丁重放逐文件一致。原有 69 文件补丁保持逐字节不变，没有新增生产逻辑文件或权限。

## 后续历史核对

同日扩大范围的通话、SIM、网络与状态审查见 [历史 Agent 同步核对](2026-12-07-agent-history-sync.md)。
后续发现并移植 Relay HTTP 重定向保护，因此需要重新构建才能应用该生产修复；
这不改变上文“仅短信通知核对本身无需部署”的范围结论。
