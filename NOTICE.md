# Provenance / 来源

This repository contains newly written, domain-neutral documentation and a small
reference implementation of a three-role workflow. Operational lessons have been
generalized; private histories, conversations, identities, credentials, production
configuration, and customer files are not part of this repository. No third-party
agent runtime or device automation implementation is bundled. Optional development
dependencies retain their own licenses.

本仓库包含新编写的通用架构文档和三角色流程参考实现。运行经验已抽象为通用原则，
不包含私人历史、聊天、身份、凭据、生产配置或客户文件。未打包第三方模型运行器或
设备自动化实现。可选开发依赖沿用其各自许可证。

## Third-party code / 第三方代码

`src/agent_workflow/web/bloub.js` is the avatar engine from
[bloub](https://github.com/jeremy-prt/bloub) (commit `b4bb3c1`, MIT, © 2026 Jérémy Perret),
bundled unmodified; its licence is kept in the file header. bloub is an independent
recreation and is not affiliated with x.ai.

`src/agent_workflow/web/bloub.js` 是 [bloub](https://github.com/jeremy-prt/bloub) 的头像引擎
（commit `b4bb3c1`，MIT，© 2026 Jérémy Perret），未经修改打包，许可证保留在文件头部。
bloub 是独立的复刻项目，与 x.ai 无关。
