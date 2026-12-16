# Mihomo：最终 DIRECT 使用系统 DNS

自动跟进 [MetaCubeX/mihomo](https://github.com/MetaCubeX/mihomo) 正式版，在上游源码上应用自定义补丁，测试通过后发布 macOS、Windows、Linux 的 amd64/arm64 核心包。

- [下载最新发布包](https://github.com/Traced/mihomo-direct-system-dns/releases/latest)
- [查看自动构建记录](https://github.com/Traced/mihomo-direct-system-dns/actions/workflows/release.yml)
- [行为、安装方式及平台限制](package/README.md)
- [首次部署补充检查与上游测试限制](validation/initial-checks.md)

macOS 和 Windows 下载包从修订 `.3` 起内置 Clash Verge Rev 的一键替换、恢复脚本。完整解压后分别双击 `install-macos.command` 或 `install-windows.cmd`，确认路径并允许管理员权限即可。会自动校验、备份、同步服务核心并验证重启版本；详情和支持范围见[安装说明](package/README.md)。

已向官方提交 [PR #3561](https://github.com/MetaCubeX/mihomo/pull/3561)，包含实现、动机、配置优先级变化和平台限制。提案基于官方 `Alpha` 分支。本仓库独立跟进官方稳定 Release。

从修订 `.4` 起，macOS 会核对 Clash Verge Rev 的占位 DNS 与当前网络的备份。原先手动设置的地址按原顺序使用，自动配置则从当前网卡重新读取，网络变化会使直连缓存失效。补丁现以官方 v1.19.35 为基线，保留该版本的 DIRECT UDP 端口冲突修复。

## 自动更新流程

每小时第 7、22、37、52 分钟检查一次官方最新稳定 Release，忽略草稿、Alpha 和预发布。GitHub 调度可能延迟。也可在 Actions → Follow upstream and release → Run workflow 手动运行；不填写版本即检查最新版。

手动运行时可勾选 `verify_only`，对已发布版本重新测试、编译和核验附件清单，不重新发布或覆盖现有下载包。

1. 下载官方 tag 并记录实际 commit；严格应用 `patches/direct-system-dns.patch`，冲突立即失败。
2. 在原生 Linux、macOS、Windows 云端 runner 运行核心与安装器回归测试、竞态检测和 go vet。macOS / Windows 额外验证安装器与本机控制接口通信。
3. 关键测试必须实际通过，不能因改名、删除、跳过而放行。Linux 另以 root 验证 DNS socket 的接口绑定与 TUN 绕过 mark。
4. 每个平台构建 amd64/arm64；原生架构运行核心版本/配置检查，另一架构编译核心及关键测试代码。
5. 等待所有系统成功，核对源码身份和六个包，生成 SHA256SUMS，上传发布草稿并核验远端摘要，最后才公开 Release。

任何一步失败都不会发布新的正式包。已发布版本不覆盖；可在 Actions 查看失败日志，修复后重跑。半途上传的草稿可安全续传。不会自动替换用户电脑上的核心。

## 维护补丁

`config.json` 记录补丁基线、补丁修订号与固定 Go 工具链。原始基线为官方 v1.19.34。源码更新可能改变行为，补丁无冲突并不能代替回归测试和实机验收。

更新补丁、工具链或包内安装器时增加 `patch_revision`，得到如 `v1.19.34-direct-system-dns.3` 的新版本。不要重写已发布版本。遇到上游冲突，在该上游版本重新适配补丁，保留各项行为回归，再手动启动工作流验证。

源码资产 `source.tar.gz` 是该次真实应用补丁后的完整源码，`custom-installer/` 包含安装器源码及启动脚本。GitHub 自动生成的 “Source code” 压缩包则只包含本自动化仓库，二者用途不同。

Release 下载列表仅包含六个核心包、`SHA256SUMS` 和 `source.tar.gz`。测试仍是发布前的强制检查，日志及报告保留在对应 Actions 运行的构建产物中（保留 14 天），不作为 Release 附件上传。安装说明保留在仓库和核心包内，构建身份保留在源码、核心包以及发布说明的元数据中。

当前自动化测试范围：`dns`、`adapter/outbound`、`adapter/outboundgroup`、`tunnel`、`config`、`hub/executor`、`constant`、`component/proxydialer`、`component/resolver`、`component/fakeip`；另对整个主模块运行 go vet。未运行全部上游协议互操作测试、微信或现场 TUN 验收，详见发布包 README。

每 28 天或上游版本变化时，将实际检查到的版本写入 `.github/upstream-status.json`，记录检查状态并维持公开仓库活动，避免定时工作流因长期无仓库活动被停用。工作流仅使用 GitHub 自带短期 GITHUB_TOKEN，不需要个人令牌、订阅、聊天数据或本机配置。

## 本地验证自动发布门槛

```sh
python3 -m unittest discover -s tests -v
```

完整运行可按 `.github/workflows/release.yml` 的步骤执行。`_work/` 是临时源码/构建目录，不提交到仓库。版权及再分发遵循上游 GPL-3.0，见 LICENSE。
