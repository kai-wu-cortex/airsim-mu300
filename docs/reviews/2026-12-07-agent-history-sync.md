# Android／通用 Agent 历史修复：MU300 核对与适配

2026-12-07（Asia/Shanghai）。承接 [短信通知适用性核对](2026-12-07-sms-notification-applicability.md)，
本轮扩大到通话、SIM、短信、号码、网络与状态五组；不将前一轮 22 个短信回归视为全部历史同步。

## 基线与授权

- MU300 develop／R29：`e2ea695798c0c2e47504ea078e4ee42428c5f114`。
- 独立工作树：`/Users/kyle/.codex/worktrees/mu300-sms-dec07/U30Air`，分支 `codex/mu300-sms-integrity`。
- AirSIM 只读源：`/Users/kyle/.codex/worktrees/voble/AirSIM`，develop `6f397a6`，同时核对未提交的 Android SIM 与短信修复；没有修改此工作树。
- 可重建基线仍为 `patches/AIRSIM_BASE` 的 `cc2ade3124ac34bec7d8c441f4b66a57a6dfec62`，不直接升级上游 HEAD。
- 仅代码、合成测试和构建。核对阶段没有连接设备、读用户短信、拨号、发送短信、录音、安装或发布；后续提交／推送按维护者指令进行。
- 当前设备系统、客户端安装版本及在线通话状态未读取；既有受支持范围仍是 README 的 U30 Air 指定音频构建。本轮不能证明 U30L／F50 或新内核实机兼容。
- MU300 的原生 AT daemon、通话控制、DSP／PCM 单所有者及私有短信库权限保持原样。

下文 Agent 路径均指固定源码应用 `patches/AirSIM-mu300.patch` 后的 `module/module-agent/`。

## 逐项核对清单

| 范围／源提交或文件 | 分类 | MU300 目标位置、证据及边界 |
| --- | --- | --- |
| 通话稳定 ID、明确结束、云端与本地事件；`docs/fixes/2026-12-06-watch-end-and-recent-call-sim.md` | 已包含设备侧对应能力 | `mu300_calls.go` 为逻辑通话分配 `mu300-UUID`；连接状态和可等价号码变化保留 ID，槽位复用换 ID；失败 CLCC 不当作结束。`mu300_urc.go` 结合新鲜终止提示与 CLCC；`calls.go` 修订号长轮询通知，`push.go: sendCallState` 使用匹配的 call ID／UUID／generation 发送显式 ended。`mu300_watch.go` 及 `internal/gateway/watch.go` 保留绑定身份与终止回执。见 terminal、watch、caller 回归。 |
| Watch 页面即时结束、iPhone 有界终止缓存、CallKit reset；同上文件 | 不适用客户端实现 | iOS／watchOS 页面、WatchConnectivity 和 CallKit 所有权逻辑留在客户端，不能由插件替代。MU300 不通过伪造已挂断来加速页面结束。 |
| 拨号失败前绑定历史来源；`docs/fixes/2026-12-06-outgoing-history-missing-source.md` | 不适用客户端实现；来源字段仍有边界 | 该故障发生于客户端尚未发送命令，设备没有事件可修复。MU300 的 `callRecord.AndroidID` 是兼容的通话身份字段，不是 producer Agent ID；推送 `AgentID` 来自配对，历史响应依赖已认证设备上下文，未增加物理 SIM 元数据。不得用当前 SIM 补写旧记录。 |
| Android 精确 Telecom account 与未知卡槽补读；`docs/fixes/2026-12-06-sim-selection-and-redmi-slot.md`，未提交的 `DefaultCallAccount`／`PrivilegedBridgeClient`／`PrivilegedBridgeProtocol`／`ShizukuBridgeManager`／`ShizukuBridgeUserService` | 不适用 Android Binder；已有 MU300 原生选卡校验 | `mu300_sim_roster.go` 只发布已确认、未过期、切卡保护未触发的当前单卡账户 `0`。未知时显式空列表清除旧云端 roster；拨号／短信显式账户重新校验当前 CPIN，不回退其他账户。没有 Android sub_id、slot_index 或 is_embedded 的来源，不生成这些字段。 |
| 完整账户身份与旧选择失效 | 已包含逻辑账户校验；物理换卡绑定仍待协议／证据 | `0` 表示当前原生单卡账户，不能证明换卡前后是同一张物理卡。现有协议无法凭此拒绝所有“换卡后仍选择旧物理卡”的情况。需要可验证的卡身份／代际及客户端、Relay 的共同契约，不能把本轮记作 Android 双卡完整身份方案已移植。 |
| PR32 `82bd5f6`：短信 producer 身份、自动注册保留 | 已包含 | `push.go: incomingSMSPushEvent.AgentID`、`store` 保留配对身份，`sendSMS` 携带 producer；`mu300_sms_identity_test.go` 验证重复注册、损坏主配置恢复、显式新配对、不同 Agent 与稳定 delivery ID。 |
| PR56 `28c9e37`／`188f150`／`6f397a6`，`docs/fixes/2026-12-06-pr56-sms-notification-dedup.md` | Android 双来源关联账本不适用；原生去重已包含 | `mu300_sms_source.go` 每次选一个已审查原生来源；`mu300_sms.go` 持久确认与稳定 delivery ID，不按相近时间或相同正文合并。E5 JSON ID 包含原生 SIM identity；传统池没有物理卡身份，不能宣称支持历史跨物理卡关联。已有 22 个补读／正文回归继续保留。 |
| 11 月 14／15／16 日 MIUI／Root／跨传输短信确认文档 | Android 回调不适用；不确定发送保护已包含 | `mu300_sms.go` 要求进程成功退出加精确原生回执；提交前持久化栅栏，结果未知不自动重发。`mu300_sms_sender.go` 只在原工具缺失且备用工具受审查时选择备用；执行失败不换工具重发。`mu300_sms_account_test.go` 覆盖云端命令重放；原生发送确认不等于运营商送达。 |
| 12 月 7 日小米敏感短信占位通知 | 不适用通知过滤；已补回归 | 原生短信不经过 NotificationListener，真实正文恰好是占位文字也必须保留。见独立短信适用性记录；本轮不复制 Android 的 0／2／10 秒通知恢复任务，不扩大读取权限。 |
| SIP／SIPS／TEL／IMS 号码归一化；既有 R27/R28 号码交接与客户端 33 项共享用例 | 已包含 | `calls.go: parseVoiceCLCC` 与 `mu300_caller_identity.go` 只归一化认可的数字 URI；校验参数、转义、控制字符与主机，未知地址保留不猜测。`mu300_caller_identity_test.go` 覆盖 33 项共享输入、语义参数、国家号码差异、槽复用以及接听后号码格式变化不结束原云会话。未放宽拨号／短信输入或认证。 |
| `88c71ff8847442796ae91d0befdaccf7ff1cfc1e` 的 Relay POST 禁止重定向 | **本轮移植** | `push.go: postJSONResponseContext` 复制 HTTP client 并设置 `CheckRedirect = http.ErrUseLastResponse`；保持已有 context、transport、timeout、结构化 HTTP 错误和 Retry-After。防止 307／308 把含设备凭据的 JSON 重放到 Location，301／302／303 也不跟随。新增 `mu300_relay_redirect_test.go`。 |
| `88c71ff` Android 动态纯本地模式、Relay egress generation gate | Android 生命周期不机械移植；MU300 自身策略已包含 | `mu300_management.go` 检查进程环境中的 local 模式与已配对 Relay 地址；地址不匹配拒绝使用旧凭据。`cmd/airsim-mu300d/management.go` 在服务停止、取得独占锁后才能保存模式／地址，下一进程使用新环境；不是 Android Binder 动态模式切换。`TestMU300ManagementPolicy` 和管理锁回归验证该模型，不宣称两种实现完全相同。 |
| `docs/fixes/2026-11-29-lan-tailnet-recovery.md` | iOS 自动端点恢复不适用；设备端接口已包含 | iOS 合并已验证 LAN／Tailnet 候选与主动探测不在插件执行。MU300 `cmd/airsim-mu300d/direct.go` 及认证网关已有显式接口绑定、配对路由证明与认证检查；本地配对不覆盖云配对。`direct_test.go` 验证绑定冲突回收、Tailnet 范围、证明及重放拒绝。 |
| `docs/fixes/2026-11-29-voble-return-reconnect.md` | 不适用 | MU300 没有 Android VoBLEGateway 的旧密钥恢复协议；LuCI 的 BlueZ 管理不是 VoBLE。客户端 Keychain 更新与退避也不能移植到 Linux Agent。保留现有 LAN／Tailscale 密钥与加密约束。 |
| `f0444963f1279595ad29c5ee4f5aab8a3938f730` Android 电量进入心跳 | 已有原生对应实现 | `mu300_battery.go`、`mu300_battery_test.go`：当前电池／充电状态与观测时间，不伪造 Android header 读数，未知／过期不作为有效电量。 |
| `bcbe3787835aa445edb1c20d6bfb932bf1fe9471` 信号真实观测时间、精确 Relay 通知识别 | 已包含 | CSQ 与厂商 RSRP 各保留真实采样时间；`mu300_signal_slots_test.go` 验证本地／云端一致、未来／过期拒绝、切卡隔离，刷新心跳不刷新旧测量。`cloud_call.go: isCloudRelayNotification` 仅放行精确 event＋role 二字段，附加动作／身份仍须验证。 |

## 确认保留的限制

- 当前短信 `sim_slot: "SIM 1"` 是现有单卡短信展示标签，不是 `slot_index`、Android sub_id，
  也不能用来给历史记录反推物理卡身份。本轮保留既有线协议，未把它扩展成虚假的物理槽号。
- `callRecord` 没有不可变的物理 SIM 快照／producer 字段；需要客户端与 Relay 消费历史
  来源时须保持认证设备上下文。若要跨换卡、跨设备的完整历史来源保证，需要协议联动。
- 云端 `sendCallState` 仍以当前 `lastCallID/lastUUID/lastGeneration` 关联；本轮没有将其
  扩展成多通话并行推送注册表，不保证多路同时通话的所有结束事件均有独立云端身份。
- 取消动态 Android egress 任务的实现未移植；MU300 采用停服务再改设置的模型。
  本轮新增保护只覆盖共享 HTTP JSON 请求，不宣称改造了所有 WebSocket／动态配对生命周期。
- PR33 通用通知转发仍未接入。`linote99` 安卓远程客户端尚无本轮新增实现，排除在完成范围之外。
- 未取得故障用户设备或原始采样；实机接听／挂断、短信收发、后台恢复、锁屏信号、切卡及
  多路通话的历史未验收项不因单元测试通过而消失。未测试硬件不标记为已适配。

## 本轮变更与验证

生产变更只有 Agent `push.go` 的 HTTP 重定向保护，来自上述 `88c71ff`。
没有调整通话／PCM、客户端、Relay、原生短信解析、SIM 来源、权限或密钥格式。
新增 `mu300_relay_redirect_test.go`，全部使用本机合成 TLS 服务和测试凭据：

1. 301／302／303／307／308 五种跳转均被拒绝，目标服务收到零请求，保留原状态码与 Retry-After。
2. 200／401／429／503 四种直连响应仍正确解析；一次调用只发一次请求，不加隐式重试。
3. 预取消、请求 deadline、client timeout 三类保持生效，client 的共享策略不被改写。

未修复时五种重定向测试均复现跨端点请求；修复后 12 个子场景通过。
测试开发时超时模拟服务的退出等待曾阻塞，已给测试服务增加显式退出通道；不是生产超时策略变更。

- 隔离 Agent：`go test -mod=vendor -race -json ./...` 通过，370 个顶层测试、248 个子测试；
  包含本轮 12 个场景和前一轮 22 个短信场景。`go vet -mod=vendor ./...` 通过。
- 网关：`go test -race ./...` 与 `go vet ./...` 通过，覆盖 cmd、audio、gateway、pairing 四包。
- Node：`node --test scripts/*.test.mjs`，79 项通过。
- 固定源码重新解包并应用补丁：71 文件与已测试源码逐字节一致。相对于前一轮 70 文件，
  只有 `push.go` 变化，另外 69 文件补丁逐字节不变；新增一个重定向测试文件。
- `git diff --check` 通过。没有变更依赖、删除版权声明或引入第三方库。

原始机器日志只保存在隔离工作树的 `out/history-*`，不提交或发布。

## 构建与交付状态

本轮改变了运行代码，旧 R29 不会自动获得保护；要应用需重新构建 Agent 并打包安装。
Linux arm64 Agent 交叉编译通过（CGO 关闭、静态 ARM aarch64 ELF），结果在本工作树 `out/airsim-agent-history-dec07`，不是已签名发布包。
本次不制作 Release、不操作 USB 设备；安装与实际 Relay／客户端行为留待后续明确安排。

独立工作树验收后，四个评审文件按内容哈希保护同步到本地 `develop` 工作树，
保留既有修改。维护者随后授权将这些修复 commit／push 到 develop，暂不发布 Release；线上 R29 安装包保持原样。

## Android Remote 通知已撤销

2026-12-07 用户澄清需求为原有 AirSIM Standalone 主机 App 内的本机通话／短信 UI，
不采用独立远程客户端。此前 Remote 能力、专用配对及短信副本协议全部撤销，
不进入 MU300 后续适配计划，见 [撤销记录](2026-12-07-android-remote-protocol.md)。
历史 SMS／SIM／IMS、通话与 Relay 重定向修复仍然有效。MU300 从未实现或部署该 Remote 方案。
