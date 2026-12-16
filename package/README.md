# Mihomo DIRECT 系统 DNS 自定义核心

最终出站为 DIRECT（包括代理组最终选择 DIRECT）时，使用当前系统网络提供的 DNS，独立缓存并绑定实际接口，避免再次进入自身 TUN/DNS 劫持。规则匹配所需的 IP 解析以及代理路径保持原有行为。fake-ip 还原域名后按实际出口处理；直连重新解析得到的 IP 不再重新匹配规则。

DIRECT 建连的显式 hosts/IP 保持原含义，其余域名优先使用本实现的系统 DNS。`direct-nameserver`、`direct-nameserver-follow-policy`、`nameserver-policy` 不能覆盖最终 DIRECT 的决定，启动日志明确提示。`nameserver-policy` 仍参与规则匹配阶段和代理路径。没有新增配置项，也不写死公共 DNS。

## 安装与校验

这是独立 Mihomo 核心包，不包含 Clash Verge 等图形客户端。

1. 选择 macOS (`darwin`)、Windows 或 Linux，再选择 CPU 架构。Apple Silicon / ARM64 选 `arm64`；Intel/AMD 64 位选 `amd64`。
2. 下载同一 Release 的 SHA256SUMS，在解压前校验压缩包的 SHA-256。macOS 使用 `shasum -a 256 文件名`；Linux 使用 `sha256sum 文件名`；Windows PowerShell 使用 `Get-FileHash 文件名 -Algorithm SHA256`，与 SHA256SUMS 对照。
3. 完整解压到一个文件夹，保留里面的核心、安装器、脚本和 `BUILD-METADATA.json`。

### macOS 和 Windows：一键替换 Clash Verge Rev 核心

从 `direct-system-dns.3` 开始，包内提供安装和恢复入口。适用于 Clash Verge Rev 2.5.10、2.6.0 及使用相同官方核心安装协议的版本。先安装或更新客户端并启动一次，确认客户端服务正常后再替换核心。脚本不安装图形客户端，也不修改订阅、规则或系统 DNS 设置。

macOS 使用 TUN 和 fake-ip 时，Clash Verge Rev 可能会在网卡上临时写入占位地址。修订 `.4` 会检查当前网络服务的标识及对应的 `.original_dns` 备份。若原来手动指定了 DNS，就按原顺序使用。如果原来是自动获取，则使用当前网卡下发的 DNS。网络切换后重新选择，并保留特定域名的独立解析路径。仅凭单个 IP 地址不能判定发生了接管。没有匹配的备份时沿用 macOS 当前解析设置。已确认接管但原始配置损坏或网络未提供 DNS 时返回错误，不退回占位地址或订阅 DNS。

| 系统 | 安装 | 恢复上一次备份 |
| --- | --- | --- |
| macOS | 双击 `install-macos.command` | 双击 `restore-macos.command` |
| Windows | 双击 `install-windows.cmd` | 双击 `restore-windows.cmd` |

安装器会显示识别出的客户端路径，按 Enter 确认后申请管理员权限。macOS 在终端输入登录密码，输入时不会显示字符；Windows 在系统权限弹窗中确认。运行中的核心会短暂重启，完成后显示实际运行版本。客户端关闭时只替换文件，之后启动客户端检查版本包含 `direct-system-dns`。

脚本自动选择客户端当前使用的稳定版或 Alpha 核心，校验下载包中的核心，分别备份应用目录和服务目录的旧核心。服务目录通过 Clash Verge 官方安装器更新，避免只换应用文件、后台仍运行旧核心。替换或版本验证失败时尝试恢复原核心，并明确报告恢复结果。重复安装同一文件会保留原来的备份。

备份保存在 Clash Verge 用户数据目录内的 `direct-system-dns-backups`，成功后会显示完整路径；保留此目录才能使用恢复入口。恢复针对当前客户端和对应服务路径，不会拿另一个客户端的备份覆盖。

这些包未做 Apple 公证或 Windows 代码签名。若系统阻止首次打开，先核对下载来源和 SHA256SUMS，再按系统界面允许该文件运行；不要关闭全局安全保护。macOS 可先右键脚本选择“打开”，必要时在“系统设置 → 隐私与安全性”允许对应安装器。

自动识别只扫描常见安装位置；多个安装目录、自定义配置目录可使用安装器参数指定。例如在解压目录的终端执行 `./core-installer --app "/Applications/Clash Verge.app" --data-dir "你的用户配置目录"`；Windows 使用 `core-installer.exe` 和对应 Windows 路径。`--check` 仅检查包和安装位置，不替换、不重启、不提权；它不等于完整安装验收。

### Linux 和其他客户端

使用客户端支持的自定义核心方式手动替换，先保留当前可用核心。客户端要求 `verge-mihomo` 等名称时按其要求命名。直接运行核心时可使用 `./mihomo -d 配置目录`，Windows 使用 `mihomo.exe -d 配置目录`。重启后检查版本包含 `direct-system-dns`。

`example.yaml` 使用独立端口且不启用 TUN，只用于配置检查；实际使用仍保留你的订阅和规则。更新图形客户端或使用官方内核更新功能可能覆盖自定义核心，更新后检查运行版本。

GitHub 只自动发布下载包，不会自动替换你的电脑上的核心。

## 平台限制与测试范围

- macOS：读取 scutil 的动态 DNS、域名范围，按接口绑定。此前有 Apple Silicon 微信实机与物理/TUN 抓包记录；每次自动发布不重新运行这些现场测试。拒绝未知本机 DNS 转发器，IPv6-only mDNS 未支持。
- Windows：读取 IP Helper 网卡 DNS 与路由开销，绑定出站接口。云端原生测试包含 Windows ABI 与真实绑定 socket；不等于用户 TUN 实机验收。NRPT、启用的系统加密 DNS、相同开销多链路 DNS 目前明确报错。
- Linux：读取 resolv.conf，或通过 D-Bus 获取 systemd-resolved 上游与域名路由。绑定接口及核心输出 mark；云端额外验证 SO_BINDTODEVICE/SO_MARK。systemd-resolved 的 DoT/DNSSEC 策略和未知本机转发器明确拒绝，完整 TUN/nftables 现场场景未自动验收。
- 其他系统不在本仓库发布范围内。网络绑定失败或没有安全系统 DNS 后端时明确失败，不静默改用代理 DNS。

每个 Release 提供六个核心包、SHA256SUMS 和完整对应源码。构建身份包含在源码与核心包内，补丁保留在仓库；三个系统的测试日志和报告保留在对应 Actions 运行的构建产物中（保留 14 天），不再作为 Release 附件。报告列出跳过项；关键 DIRECT/代理/缓存/fake-ip/规则回归测试必须通过。另一个 CPU 架构交叉编译并编译测试代码，不能标作两种架构均已原生运行。

安装器另有跨系统文件替换、备份、故障恢复测试，macOS 原生 Unix socket 和 Windows 原生命名管道测试验证本机核心控制通信。这些是隔离测试，不代表每个客户端版本、管理员弹窗和用户机器都完成了端到端安装验收。

上游：https://github.com/MetaCubeX/mihomo

自动发布仓库：https://github.com/Traced/mihomo-direct-system-dns

遵循上游 GPL-3.0 许可证，见 LICENSE。
