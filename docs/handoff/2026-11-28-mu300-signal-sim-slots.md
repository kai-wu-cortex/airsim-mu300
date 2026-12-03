# MU300 信号与 SIM 列表候选

2026-11-28，develop。用户授权修复设备端信号并安装到 USB U30 Air，由用户测试云端自检。
未授权本轮真实通话、短信或录音；未修改 AirSIM 客户端或 Relay。

## 完成

- 上轮未提交的云端 SIM roster、账户 0 校验继续保留。
- 原生 RSRP 保留真实 ts；VoWLAN 健康/后台事件与云端共用当前单卡信号。
- CSQ 瞬时失败保留原采样到自然过期，不刷新时间；SIM 过渡前缓存隔离。
- Agent/网关 race/vet、77 项 Node、67 文件隔离补丁重放、Relay 字段兼容通过。
- 签名 APK `out/signal-slots-candidate/assets/luci-app-airsim-0.1.0_p20261128-r28.apk`。
  SHA-256 `4117fd6ee0c1def37b74d9729988fe968b8b10e39ce0eb758f70a938d1ad5398`。
  公钥为既有项目发布公钥；签名验证与提取后二进制比对通过。
- 结果 `out/signal-slots-candidate/validation.json`；候选安装脚本位于同目录，尚未执行。
- Agent 测试树 `out/agent-source.KpyzPf`；最终重放树路径保存在 `out/signal-slots-replay-path`。

## 安装阻塞与下一步

用户回复“连了”后再检查，Mac 仍只枚举 Xiaomi USB Hub，无 U30 ADB 或 USB 网卡。
192.168.78.1 路由经过 Wi-Fi en0，SSH 公钥与旧记录不匹配，未绕过检查或登录。
因此候选**尚未安装**，无设备状态变化，也未提交/推送/发布。

连接恢复后先确认是用户指定 U30 Air，运行 OpenWrt；读取型号、版本、内核、空闲状态。
安装已获授权，空闲预检后按候选脚本在设备内备份配置/身份/软件包，安装并检查版本、
服务、配对保留、原生信号时间及本地/云端卡项。不要把物理接线声明当作 SSH 身份验证。
如需停服务但存在电话，等用户手动挂断，不代挂。

随后请用户测云端自检，以及 VoWLAN/云端分别锁屏超过五分钟后的信号变化。
若设备持续上报而锁屏后仍消失，继续核对客户端后台刷新；不能承诺设备端修复能解除
系统对客户端的后台限制。长通话仍跳过元数据轮询，过期显示未知是保留的保护边界。


## 2026-11-29 安装完成（更新此前阻塞状态）

USB 已识别历史 U30 Air，OpenWrt 25.12.6 / aarch64 / 5.4.254-gb50db5b6224c。
只读音频、通话、媒体、短信预检通过。执行已准备且已获授权的安装脚本，签名及
SHA-256 校验成功，从 0.1.0_p20261123-r26 升至 0.1.0_p20261128-r28。
设备内备份：`/mnt/mu300-disk/extra/airsim/backups/signal-slots-20261128.HKegCJ`。
配置、管理身份与既有 VoWLAN 配对逐文件比较一致；启动 ID 与内核未变。

Agent/桥与签名候选包内二进制哈希一致。Agent 健康与后台事件均有当前单卡信号，
经过真实签名的 VoWLAN /v1/health 请求身份校验通过，信号为原生 vendor_rsrp，
该次约 -94 dBm / 3 格，采样持续更新；检查时样本年龄 11 秒。
云端 configured/cloud_enabled/command_connected/call_push_ready 均为 true。
没有代拨、接听、发短信、录音或重启设备。

证据保存在忽略目录内 `installed-status.json`、`signed-health-check.json` 与更新的
`validation.json`。手机云端自检与 VoWLAN/云端锁屏信号显示等待用户验收；本轮未提交或发布。
