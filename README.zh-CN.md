# 三层 Agent 协作模板

[English](README.md) · [简体中文](README.zh-CN.md)

一套通用架构模板：**一个总管、每个任务一个负责人、执行 Agent 完成具体工作。**
说明长任务怎样跨对话接续、人怎样保留决定权，以及 Agent 怎样清楚自然地沟通。

仓库包含中英文角色手册、架构与运维说明、配置样例、数据协议、行为测试和可运行的本地参考实现。
**本地演示用确定性的程序模拟角色，不调用模型、消息平台或手机。真实接入需要实现适配器。**

## 架构

```mermaid
flowchart TB
    H[使用者] <--> M[总管]
    I[消息 / 文件 / 定时事件] --> M
    M <--> O1[任务负责人 A]
    M <--> O2[任务负责人 B]
    O1 <--> W1[执行 Agent]
    O2 <--> W2[执行 Agent]
    S[(持久状态与版本文件)]
    M <--> S
    O1 <--> S
    O2 <--> S
    W1 <--> S
    W2 <--> S
    M --> C[消息渠道 / 手机工具]
    O1 -->|批准的版本| C
    O2 -->|批准的版本| C
    C --> R[接收端事实核对]
    R --> S
```

一个决定只有一个负责人。后台程序传递请求、取得资源、采集事实、唤醒对应角色，
不成为新的业务决策者。检查工具把发现交给任务负责人，批准仍由负责人明确作出。

## 运行本地示例

升级 v1 状态前先停止旧写进程；`migrate` 全程持写锁，用独立只读连接生成并验证备份。
studio 在打印的地址提供浏览器里的决策台；同一个决策台也有带系统通知的 macOS 应用，见[桌面应用](docs/zh-CN/desktop.md)。

需要 Python 3.11 或以上版本。在仓库中直接运行，无需安装依赖：

```bash
PYTHONPATH=src python3 -m agent_workflow demo --root . --language zh-CN
PYTHONPATH=src python3 -m agent_workflow show TASK-DEMO --root .
PYTHONPATH=src python3 -m unittest discover -s tests -v
python3 scripts/check_docs.py
PYTHONPATH=src python3 -m agent_workflow serve --root .
PYTHONPATH=src python3 -m agent_workflow studio --root . --me human:local
PYTHONPATH=src python3 -m agent_workflow migrate --root .
```

PowerShell 先执行 `$env:PYTHONPATH = 'src'`，并把 `python3` 换成 `python`。
也可用 `python3 -m pip install -e .` 安装，再使用 `agent-workflow` 命令。

虚构的产品对比任务依次完成首版、接收反馈、重新打开持久记录、保存修订版、负责人批准、
人授权发送、模拟发送、独立核对本地接收文件。成果放在 `workspace/`，SQLite 状态保存在 `state/`，
两者均不进 Git。换一个 `--root` 可以重新演示完整流程。

## 建议阅读顺序

1. [文档导航与实现范围](docs/zh-CN/README.md)
2. [架构与决定权](docs/zh-CN/architecture.md)
3. [任务生命周期与控制](docs/zh-CN/task-lifecycle.md)
4. [角色手册](agents/zh-CN/manager.md)与[共同沟通规则](agents/zh-CN/communication.md)
5. [怎样说人话](docs/zh-CN/communication.md)
6. [数据协议](docs/zh-CN/contracts.md)、[适配器](docs/zh-CN/adapters.md)与[部署](docs/zh-CN/deployment.md)
7. [运维](docs/zh-CN/operations.md)、[定制](docs/zh-CN/customization.md)与[测试](docs/zh-CN/testing.md)

## 目录

| 位置 | 用途 |
|---|---|
| `agents/en/`、`agents/zh-CN/` | 对应的角色手册，每个会话只加载一种语言 |
| `docs/en/`、`docs/zh-CN/` | 对应的架构和操作说明 |
| `config/` | 接入和表达偏好样例，本地 CLI 不读取 |
| `src/agent_workflow/` | 小型本地状态、执行与交付参考实现、适配器接口，以及查看器和工作台页面（`web/`） |
| `desktop/` | Agent Studio macOS 应用：包住内置引擎的 Tauri 外壳 |
| `schemas/` | 带版本的数据协议 |
| `examples/` | 虚构沟通场景与协议示例 |
| `methods/` | 任务验收与有证据的复盘方法 |
| `tests/`、`.github/workflows/` | 行为测试、文档检查与 CI |

## 实现边界

参考实现面向单个使用者在一台主机上协调多个任务。SQLite 事务保护本地并发更新。
共享设备明确登记占用；执行租约过期后，需要核实旧执行已经停止，才释放资源。
数据库中的执行令牌无法自行停止外部进程，也不能单独保证远端动作安全。

真实模型调用、消息身份认证、自动任务路由、自主调度、手机界面操作、账号切换及跨主机部署，
属于文档说明的接入工作，尚未内置。详见[实现范围表](docs/zh-CN/README.md)。
仓库不包含原系统的生产配置或运行历史。

[MIT 许可证](LICENSE) · [维护说明](CONTRIBUTING.zh-CN.md) · [来源说明](NOTICE.md)
