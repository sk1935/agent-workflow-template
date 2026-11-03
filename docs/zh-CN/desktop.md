# 桌面应用（Agent Studio）

[English](../en/desktop.md) · [文档目录](README.md)

Agent Studio 把[运维](operations.md#本地工作台)里的决策台做成 macOS 应用。它自带 Python，
运行同一个 `agent-workflow studio` 引擎，不用另外安装。关掉窗口后照常运行；有事等你时弹系统通知，
Dock 图标上显示待办数。

本版支持 macOS 12 及以上的 Apple 芯片 Mac。应用没有用 Developer ID 签名，第一次打开时 macOS 会拦一次。

## 安装

1. 打开 `Agent-Studio-<版本>-macos-arm64.dmg`，把 **Agent Studio** 拖进「应用程序」。
2. 从「应用程序」里打开。macOS 提示无法验证开发者时，点「完成」。
3. 打开「系统设置 → 隐私与安全性」，在下方找到关于 Agent Studio 的提示，点「仍要打开」并确认。
   每份下载的副本只需要做一次。
4. 询问是否允许通知时，选允许。

每个构建都附带 `<dmg>.sha256`。如果不是从项目的发布页下载，可以用 `shasum -a 256 <dmg>` 核对。

## 第一次打开

第一次打开时，应用在自己的数据文件夹里建一个空项目并打开它，不放演示数据，也不碰其他文件夹。
你在记录里的身份是 `human:<登录名>`，可以在 `settings.json` 里改（见下文）。

## 项目

![设置里的两个项目](../images/desktop/settings-zh-dark.webp)

- **添加项目**：菜单「文件 → 添加项目…」（⌘O），或设置里的「添加项目…」，在系统对话框里选文件夹。
  没有状态库的文件夹会初始化成空的版本 2；已经是项目的文件夹按原样打开；版本 1 的项目显示
  「升级（先备份）」按钮。
- **移除项目**：设置里的「移除」。只是应用不再管理它，文件夹和数据原样保留。
- 同一个项目同一时刻只能有一个 studio 写入。如果终端里的 `agent-workflow studio` 已经占用了某个项目，
  应用里这个项目显示为只读。

项目放在「文稿」「桌面」或「下载」里时，macOS 可能会问一次是否允许 Agent Studio 访问。
应用是 ad-hoc 签名，换成新构建后这个询问可能再出现一次。

## 新建任务

![新建任务里的文件夹选择](../images/desktop/newtask-zh-light.webp)

交付位置旁边的「选择…」打开系统的文件夹选择框；也可以直接填绝对路径。

## 通知和 Dock 角标

- 每出现一件需要你处理的新事项，弹一条通知：授权发送、回答提问、验收成果、发送受阻或待核对、
  处理反馈、等你补充、已暂停。一次出现好几件，或者应用没开期间出现的，合并成一条汇总。
- 点通知打开对应的项目和任务。
- 窗口在前台时，新事项只进通知中心，不弹横幅，因为收件箱里已经能看到。
- Dock 角标是所有项目的待办总数。
- 每件事项只通知一次。通知过的记录在 `notified.json` 里，重启不会重复弹；事项处理完后，
  对应的通知会从通知中心移除。
- 「勿扰」「睡眠」等专注模式下，横幅和其他应用一样被挡住。

## 关闭和退出

- 关窗口只是隐藏，点 Dock 图标恢复。
- **⌘Q** 停止引擎并退出。有执行在跑时会先确认。
- 引擎意外退出时，应用会重新拉起它，窗口自动重新连上。

## 文件位置

| 内容 | 位置 |
|---|---|
| 设置（`me`、`projects`、上次的 `port`） | `~/Library/Application Support/dev.agentworkflow.studio/settings.json` |
| 已通知的事项 | `~/Library/Application Support/dev.agentworkflow.studio/notified.json` |
| 默认项目 | `~/Library/Application Support/dev.agentworkflow.studio/projects/` |
| 应用日志 | `~/Library/Logs/dev.agentworkflow.studio/shell.log` |
| 引擎日志（stderr） | `~/Library/Logs/dev.agentworkflow.studio/engine.log` |

改 `settings.json` 前先退出应用。要换身份，把 `me` 改成 `human:<名字>`（不以空格开头，`human:` 后最多 64 个字符）。

## 组成

- 外壳是 Tauri 2（`desktop/src-tauri/`）。它从应用包里启动
  `python3.12 -I -B -m agent_workflow studio --handshake --port 0 --me … --root …`，从第一行读出端口和 token，
  在窗口里打开 `http://127.0.0.1:<端口>/#token=…`。上次的端口空着就沿用，页面保存的语言和当前项目因此不丢。
- 页面就是 `agent-workflow studio` 给浏览器用的同一份 `src/agent_workflow/web/`。在应用里它多三个外壳命令：
  选文件夹、添加项目、移除项目。这三个命令在运行时只授权给主窗口里当前引擎的地址；添加项目不接受页面传来的路径，
  只认系统选择框选中的文件夹。其他 Tauri 命令一律拒绝；窗口不能跳到别的地址，也不能开新窗口。
- 外壳订阅 `/api/events`，每次有变化就读 `/api/attention`，据此发通知、改角标。外壳没有业务逻辑，也不打开 SQLite。

## 从源码构建

需要：Apple 芯片的 macOS、Xcode 命令行工具、Rust（stable）、Node.js 20 及以上。

```bash
cd desktop
npm ci
./scripts/build-dmg.sh      # 生成应用和 dist/Agent-Studio-<版本>-macos-arm64.dmg
```

`build-dmg.sh` 调用 `tauri build`，后者先运行 `scripts/bundle-engine.sh`：下载固定版本的
python-build-standalone 3.12（校验 SHA-256，缓存在 `~/Library/Caches/agent-studio-build`），去掉引擎用不到的部分，
再把 `agent_workflow` 装进去。dmg 用 `hdiutil` 生成，构建过程不会请求控制「访达」。

CI 在改动 `desktop/` 的 PR 上构建 dmg；打 `desktop-v*` 标签时把构建结果放进 GitHub 的草稿 Release。
