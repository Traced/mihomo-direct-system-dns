# Mihomo DIRECT 系统 DNS 自定义核心

最终出站为 DIRECT（包括代理组最终选择 DIRECT）时，使用当前系统网络提供的 DNS，独立缓存并绑定实际接口，避免再次进入自身 TUN/DNS 劫持。规则匹配所需的 IP 解析以及代理路径保持原有行为。fake-ip 还原域名后按实际出口处理；直连重新解析得到的 IP 不再重新匹配规则。

DIRECT 建连的显式 hosts/IP 保持原含义，其余域名优先使用本实现的系统 DNS。`direct-nameserver`、`direct-nameserver-follow-policy`、`nameserver-policy` 不能覆盖最终 DIRECT 的决定，启动日志明确提示。`nameserver-policy` 仍参与规则匹配阶段和代理路径。没有新增配置项，也不写死公共 DNS。

## 安装与校验

这是独立 Mihomo 核心包，不包含 Clash Verge 等图形客户端。

1. 选择 macOS (`darwin`)、Windows 或 Linux，再选择 CPU 架构。Apple Silicon / ARM64 选 `arm64`；Intel/AMD 64 位选 `amd64`。
2. 下载同一 Release 的 SHA256SUMS，在解压前校验压缩包的 SHA-256。macOS 使用 `shasum -a 256 文件名`；Linux 使用 `sha256sum 文件名`；Windows PowerShell 使用 `Get-FileHash 文件名 -Algorithm SHA256`，与 SHA256SUMS 对照。
3. 保留当前可用核心以便恢复。通过客户端支持的自定义核心方式安装；客户端要求 `verge-mihomo` 等名称时按其要求命名。直接运行核心时可使用 `./mihomo -d 配置目录`，Windows 使用 `mihomo.exe -d 配置目录`。
4. 重启核心后检查版本应包含 `direct-system-dns`。失败时恢复之前保留的核心。

`example.yaml` 使用独立端口且不启用 TUN，只用于配置检查；实际使用仍保留你的订阅和规则。更新图形客户端或使用官方内核更新功能可能覆盖自定义核心，更新后检查运行版本。

macOS 包未做 Apple 公证，客户端安装方式可能需要管理员认证。仓库不会自动修改你的电脑或网络设置。

## 平台限制与测试范围

- macOS：读取 scutil 的动态 DNS、域名范围，按接口绑定。此前有 Apple Silicon 微信实机与物理/TUN 抓包记录；每次自动发布不重新运行这些现场测试。拒绝未知本机 DNS 转发器，IPv6-only mDNS 未支持。
- Windows：读取 IP Helper 网卡 DNS 与路由开销，绑定出站接口。云端原生测试包含 Windows ABI 与真实绑定 socket；不等于用户 TUN 实机验收。NRPT、启用的系统加密 DNS、相同开销多链路 DNS 目前明确报错。
- Linux：读取 resolv.conf，或通过 D-Bus 获取 systemd-resolved 上游与域名路由。绑定接口及核心输出 mark；云端额外验证 SO_BINDTODEVICE/SO_MARK。systemd-resolved 的 DoT/DNSSEC 策略和未知本机转发器明确拒绝，完整 TUN/nftables 现场场景未自动验收。
- 其他系统不在本仓库发布范围内。网络绑定失败或没有安全系统 DNS 后端时明确失败，不静默改用代理 DNS。

每个 Release 提供六个核心包、SHA256SUMS 和完整对应源码。构建身份包含在源码与核心包内，补丁保留在仓库；三个系统的测试日志和报告保留在对应 Actions 运行的构建产物中（保留 14 天），不再作为 Release 附件。报告列出跳过项；关键 DIRECT/代理/缓存/fake-ip/规则回归测试必须通过。另一个 CPU 架构交叉编译并编译测试代码，不能标作两种架构均已原生运行。

上游：https://github.com/MetaCubeX/mihomo

自动发布仓库：https://github.com/Traced/mihomo-direct-system-dns

遵循上游 GPL-3.0 许可证，见 LICENSE。
