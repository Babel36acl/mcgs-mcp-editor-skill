# Jet4 纯文件写回与发布纪律

维护基线：2026-12-11（REA s07 轮次，NAS 工作区 `/vol1/1000/mcgs-rea`）。实现与验证器在 REA 工作区 `out/s07/`（`work/rea-nas/s07/mcpfile.py` 等），不随技能分发；本页记录已证能力、发布纪律与未闭合的宿主验收。

## 能力

容器内 `.MCP`（Access MDB / Jet 4）**纯文件写回**，不依赖 pyodbc 或 Windows Access 驱动：

- 只改 `WndUser.lbObjects` 的 LVAL memo 单元；等长与变长两种编辑均支持（变长处理 LVAL 链、页分配/回收、record count/trailer）。
- 字段偏移由 `out/s04/<kind>/fields.json` profile 提供，不按 kind 猜；`0x5026` 与未知 kind 明确拒绝；白名单外 rectangle 拒绝。
- 输出排他新建（`xb`），源文件 sha256 不变。

证据：13/13 套件 188 断言 rc=0；等长/变长两例对宿主保存结果逐字节复现（变化页 5 个未解释字节内一致、26 cell 长度与 SHA-256 一致）；Jackcess 独立回读一致；`SHA256SUMS` 4/4。

## 发布纪律（7 轮独立审查沉淀）

1. 期望镜像由冻结源字节 + 冻结 cell 定义**独立导出**（`pageplan.py`），不信任写入器自己的记账。
2. 双 reader（含 Java Jackcess oracle）独立回读：行数、有序 ID、逐 cell 前后像比对；漏 ID/重复/错 cell 均拒。
3. 暂存用 `O_TMPFILE` 匿名 inode（目的目录同文件系统，全程无目录项）；提交 = `os.link` 一步原子排他；**目的名在链接前不存在**。
4. 提交后整镜像读回；`open`/`fstat`/`pread` 的 I/O 失败按契约降为告警（`published_readback.ok=false`），不回滚已提交件。
5. 负例 fail-closed：越界 rectangle、窗口名不一致、无效 Jet 头等 12/12 拒绝且无输出；同页非目标字节改动、未记账写入、迟到写入一律拒。

## 宿主验收（未执行，唯一缺口）

两份交付件 `out/s07/accept/{case-equal,case-varlen}.MCP`（SHA256SUMS 4/4）待 Windows 宿主按 `out/s07/ACCEPTANCE.md:299-313` 验收：复制到工作机 → McgsPro 打开（等长：窗口 26「定长A」，变长：窗口 73「报警_单」）→ 核对目标控件（等长标签文本 `EQU`；变长按钮名 `控件2-长名称变长测试`）→ `Ctrl+E` 编译无损坏 → 保存重开 → **回传宿主保存后的文件**做页级 diff。未回传文件视为验收未完成；历史或容器结果不能代替宿主验收。

## 宿主 GUI 自动化环境要点（McgsPro 3.5.1 @ work_pc 实测）

- McgsPro 以管理员权限运行（manifest `requireAdministrator`）：普通权限脚本的 `SendMessage`/`BM_CLICK`/`SendInput` 被 UIPI 拦截，交互一律走 CUA 高完整性 daemon。
- 标签/按钮类构件需要写 `Program Files\McgsPro\Program\library\styles\*.ldb`；普通权限实例必弹 Jet 错误并禁用主窗口。
- 启动弹「检测到上一次运行时未正确关闭，是否恢复至最近一次备份工程？」——必须选「否」，否则加载的是备份不是目标文件。
- 输入框绑定同时改名称与对象 ID；空绑定用 `input_bind_empty`，非空前像（已有绑定）会拒绝，重绑需走宿主 GUI 或工具链重绑能力。
