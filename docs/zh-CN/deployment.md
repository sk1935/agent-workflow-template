# 部署

[English](../en/deployment.md)

## 本地参考实现

需要 Python 3.11 以上，运行代码仅使用标准库。macOS/Linux 在仓库目录执行：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/agent-workflow demo --root . --language zh-CN
.venv/bin/agent-workflow show TASK-DEMO --root .
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python scripts/check_docs.py
```

Windows 使用 `.venv\Scripts\python.exe` 和 `.venv\Scripts\agent-workflow.exe`。
免安装运行和 PowerShell 环境变量写法见[首页](../../README.zh-CN.md)。
开发依赖增加协议校验，正常运行无需其他依赖，安装构建工具除外。

## 运行文件

| `--root` 下的位置 | 内容 |
|---|---|
| `state/workflow.sqlite3` | 任务、要求、执行、批准、交付、问题、输入和有序事件 |
| `state/backups/` | 已验证的迁移前状态备份 |
| `state/studio.lock` | studio 项目所有权锁 |
| `workspace/<task>/outputs/<run>/` | 每轮保留的成果 |
| `workspace/<task>/receiver/` | 本地演示的接收文件 |

这些是 Git 忽略的私人运行文件。关闭再打开 `Store`，任务身份与事实仍在。
CLI 提供本地演示、查看和显式迁移；studio 增加本地人的决策 API，不是自主运行器或调度器。

## 逐步接真实环境

1. 加载同一种语言的共同约定、角色手册和沟通手册，运行器绑定逻辑服务、账号和会话身份。
2. 实现可信的模型运行适配器和持久执行程序。
3. 接一个消息渠道，核身份和回复关系，建立持久的正式答复发送记录。先验证只读收件核对，再试实际发送。
4. 任务确实需要时再接共享手机或桌面，完成设备校准和目标准确性验收。
5. 用现有总管和负责人处理新消息、执行结果、输入到达、人工回答及关注时间触发的唤醒。

`config/*.example.toml` 说明接入配置意图，不是已启用的服务配置，没有组件自动加载它。
实际适配器需要实现配置读取与校验，样例换成逻辑引用。
只有真实接入需要凭据时才复制 `.env.example`。

## 支持范围

本地参考代码使用 Python 标准库。CI 在 Ubuntu 的 Python 3.11 和 3.13 上验证。
系统服务、消息软件、手机自动化、网络文件系统和外部模型运行器需要各自实测的部署说明。
上述命令不安装生产常驻服务。

## 本地决策服务

`agent-workflow studio` 运行本地 HTTP 决策服务，不是自主运行器。仅使用 Python 标准库，保持回环绑定并保护每次启动的 token。不会安装外部模型、邮件或消息连接器。

studio 使用 POSIX flock，本轮支持 macOS/Linux。核心演示和查看器与未来 Windows studio 锁适配分开。
