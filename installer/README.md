# Clash Verge Rev 核心安装器

独立 Go 模块，面向 macOS / Windows。由包内 `.command` / `.cmd` 启动，无需用户安装 Python 或 Go。遵循仓库 GPL-3.0 许可证。

自动识别 Clash Verge Rev 的应用位置和当前用户数据，读取已选核心及本机控制接口。支持 2.5.10 的 `clash-verge-service-install --prepare-install --core-only --core NAME FILE` 协议；不会重新安装整个服务。macOS 通过 sudo、Windows 通过系统 UAC 提权，传递提权前解析出的用户目录。

更新前验证包内核心 SHA-256、平台、架构和版本。应用核心与受保护服务核心分别备份；更新服务副本使用客户端自带安装器。客户端运行时通过 Unix socket / Windows 命名管道请求重启并核验版本，失败尝试恢复两个副本及运行版本。备份索引只在全部成功后更新。

`--check` 只读检查包与安装位置，不进行真实替换、提权或重启。`--restore` 恢复最后一次成功操作之前的核心；`--app`、`--data-dir` 可指定自定义目录。关闭客户端安装时只能验证文件，需启动客户端后确认运行版本。

```sh
go test -race -count=1 ./...
go vet ./...
go build -trimpath -o core-installer .
```

测试在临时目录模拟应用与服务文件，验证失败恢复；原生 macOS / Windows 使用真实 Unix socket / 命名管道测试控制协议。不会修改开发机已有客户端。Linux 仅执行通用事务测试，不发布 Linux 一键安装器。
