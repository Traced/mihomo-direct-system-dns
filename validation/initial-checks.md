# 首次部署的补充检查

日期：2026-12-03。官方基线：`v1.19.34` / `0455d0d28c4526937380505153e65a843d8612e8`。

本地 macOS arm64、Go 1.27.1：补丁严格应用成功；发布门槛的回归测试、竞态检测、全模块 go vet、两个 macOS 架构编译、原生版本与配置检查通过。自动化故障测试覆盖缺包、报告源码混用、关键测试缺失/跳过、测试失败、上传失败及远端摘要错误，均确认不能发布正式包。

## 云端发布验收

[完整成功运行](https://github.com/Traced/mihomo-direct-system-dns/actions/runs/47054026482) 已发布 [v1.19.34-direct-system-dns.2](https://github.com/Traced/mihomo-direct-system-dns/releases/tag/v1.19.34-direct-system-dns.2)：

- macOS arm64：44 项测试（含子测试）通过，无跳过；Windows amd64：45 项通过，无跳过。
- Linux amd64：44 项通过。普通用户测试阶段跳过了需要特权的接口/mark 测试，随后以 root 单独实际运行通过；现场系统 DNS 配置快照测试未启用，不能视为已通过。
- 三个平台均通过竞态检测、全主模块 go vet、原生核心版本/配置检查，另一个架构的核心和关键测试代码也编译成功，六个包齐全。
- 正式发布前核对全部上传资产。发布后再次核对 25 个远端资产的 SHA-256，并下载 16 个文件校验，其中包括 macOS arm64 包；解压后的核心再次通过版本与示例配置检查。
- [同一版本重复检查](https://github.com/Traced/mihomo-direct-system-dns/actions/runs/47054626868) 成功跳过构建和发布，没有重复生成 Release。

首次发布阶段遇到 GitHub 按 tag 查询未发布草稿返回 404，流程因此保持草稿状态。发布脚本现通过分页列表定位草稿，再使用数字 Release ID 校验上传资产；已用真实草稿确认并增加回归测试。发布保护测试共 13 项通过。

## Release 附件与 Actions 更新

2026-12-03（America/Sao_Paulo）按维护要求精简已发布版本和后续发布附件：保留六个核心包、`SHA256SUMS` 与完整源码 `source.tar.gz`，移除 17 个测试日志、报告及重复说明附件。六个核心包和源码的资产 ID、大小及 SHA-256 均保持不变；校验清单仅覆盖保留的七个下载文件。测试报告继续作为发布门槛，并保留在对应 Actions 构建产物内。

上传/下载 Action 分别升级并固定到 `actions/upload-artifact v7.0.2` 和 `actions/download-artifact v8.0.2` 的提交，二者均使用 Node.js 24。新增 `verify_only` 手动运行选项，用于完整测试、编译和汇总校验，且不修改已发布资产。

[完整验证运行](https://github.com/Traced/mihomo-direct-system-dns/actions/runs/47238986657) 的三个系统及汇总检查全部成功，Node.js 20 弃用警告已消除；macOS 仅有 GitHub 机器容量/排队信息提示。发布保护测试现为 18 项，通过工作流语法检查；清理后再次查询已发布版本得到 `needed=false`，确认不依赖已移除的元数据附件来识别已有版本。

## 额外的上游协议检查

此外执行 `SKIP_INTEROP_TEST=1 CGO_ENABLED=0 go test -tags with_gvisor ./...` 时，上游 `listener/inbound` 并发协议测试出现错误；该全量测试没有通过，不能将定向回归通过表述为所有上游测试通过。

为排查是否由补丁引起，从上述官方提交单独导出未修改的源码，使用相同机器、工具链与参数对照 `TestInboundVless_XHTTP_H1_Encryption`。官方源码连续三次单独运行曾通过，进一步十次重复运行也在 `stream-up/nosplit/reuse/Concurrent` 复现 `io: read/write on closed pipe`，与补丁版观察到的错误一致。该测试使用本机回环上的模拟 VLESS/XHTTP 连接与模拟 tunnel，不是微信页面测试。没有修改协议实现或将这些失败改写成通过。

另做了未合入的超时处理实验：原版 XHTTP 在标准 `nettest.TestConn` 的 `PastTimeout` 检查中失败，实验实现通过该连接测试及竞态检测，但重复协议压力测试仍失败并超时。这只能说明原版超时语义与标准连接约定存在差异，不能据此认定它是协议并发失败的根因，也不能判断维护者的设计意图。实验代码已撤回，本发布补丁不修改 XHTTP 或其他代理协议。

本仓库发布门槛从一开始明确采用 README 列出的十个包作为回归范围、三个修改包的竞态检测、全主模块静态检查，以及原生核心版本/配置检查。上游协议互操作全量测试不在自动发布门槛内；本记录保留这项额外检查的失败与对照结果。每次真实云端结果以对应 Release 的日志和报告为准。
