# 宿主 GUI 自动化：CUA 提权点击经验（work_pc / McgsPro 3.5.1.7267）

维护基线：2026-12-11（REA R-03/R-05 轮次实测）。本页沉淀从 NAS 调度、在 Windows 宿主（work_pc）上以 CUA 提权点击驱动 McgsPro GUI 的经验；分「调度侧」与「执行侧」两段。CUA daemon 的具体调用机制记录在 work_pc 侧会话（A2A session `20261210_115255_ce12c073`，McgsSetPro pid 32096），本页只记已证结论与调度侧实证。

## 执行侧：提权模型（已证结论）

1. **McgsPro 以管理员权限运行**（manifest `requireAdministrator`）。普通权限脚本的 `SendMessage` / `BM_CLICK` / `SendInput` 全部被 **UIPI** 拦截——表现为点击无效或事件不触发，无报错，极易误判为「选择器错了」。**全部交互必须经 CUA 高完整性 daemon 完成**（高完整性进程代发点击，绕过 UIPI 的完整性级别检查）。
2. **样式库写入是提权的第二个硬门槛**：新建标签/按钮类构件要写 `Program Files\McgsPro\Program\library\styles\*.ldb`；普通权限实例必弹 Jet 错误（`Jet database cannot open ... '扁平风格.lib'`）并禁用主窗口；提权实例可正常创建。
3. **启动恢复提示必须选「否」**：每次启动弹「检测到上一次运行时未正确关闭，是否恢复至最近一次备份工程？」——选「是」会加载备份而非目标文件，后续所有编辑都在错的工程上做。
4. 宿主提示原文（出现过）：`Jet database cannot open '扁平风格.lib'` / `备份文件工程失败!` / 上述恢复提示。
5. 前置状态：console 会话已登录解锁（会话 ID 3）；`C:\Program Files\McgsPro\Program\mcgs_app.exe` 安装在位；目标进程 `McgsSetPro.exe`。

## 调度侧：NAS → work_pc 的派发经验（实证）

1. **通道与前置检查**：A2A `work_pc`（peer 在线探活）+ SSH（EasyTier）；开工前先核 A2A 健康、console 会话、McgsPro 安装路径与版本（R-03 实测：SSH OK → A2A OK → 版本 3.5.1 已装 → computer_use 可用，然后才派 GUI 任务）。**通道约定（用户 2026-12-11 指示）：操作电脑一律走 A2A（work_pc agent + 其 CUA/computer_use 执行），不走 SSH 远程操控；SSH 仅限文件传输与无 GUI 的批处理。**
2. **GUI 操作优先 computer_use**：卡片约定「优先用其 computer_use，失败则明确列出需要人工点哪几步」。实际全程 CUA daemon 自动完成，无人工介入。
3. **进度心跳模式**：长 GUI 任务按中间状态回报（例：「已存 3002/3008/300A，3004 编辑中；开始拉取已完成文件做校验」），调度侧据此决策继续/等待/接管，而不是等一次性交付。
4. **副本纪律**：所有编辑在独立副本上执行；生产 `.MCP` 只读（每轮开工重核实时哈希——生产件被宿主再保存过时基线要重锚，如捆扎机件 12-10 11:55 再保存后 sha 从 `56ede6b3…` 变 `2919240e…`，后续对照全部换基线）。
5. **逐样本验收**：每个样本导出 `.MCP` + 画布截图（`shots/`）+ 表达式回读（ProbeA/ProbeB/ProbeC，各对象仅带目标那一种动画连接、分段参数不同）；manifest 记 kind/源工程/实例数/sha256。
6. **证据缺口如实标注**：type 2 宿主前后像的逐字节实证未做（历史后像只有前缀吻合 `6068d0621ede871d`），不能把「前缀匹配」写成「完整复核」；只读 A2A 文件核查超时也要记为缺口，不得默认远端文件在位。

## 失败模式与绕行（实测）

| 症状 | 根因 | 处置 |
| --- | --- | --- |
| 点击/键盘事件无效、无报错 | UIPI 拦截普通权限输入 | 走 CUA 高完整性 daemon，不走普通权限注入 |
| 新建标签/按钮弹 Jet 错误、主窗口禁用 | styles `*.ldb` 写入被拒 | 提权实例运行；或预先用提权会话放好样式 |
| 加载的工程不是目标文件 | 启动恢复提示选了「是」 | 恢复提示一律选「否」；加载后核对工程内容再编辑 |
| `input_bind_empty` 对非空输入拒绝 | 工具只处理空绑定（dry-run 实测 20/21 refused） | 非空重绑走宿主 GUI 属性对话框或工具链重绑能力；空绑定才走 `input_bind_empty` |
| work_pc 中途离线（EasyTier 节点消失） | 宿主关机/重启 | 已存文件以 NAS 落盘为准；恢复后重派，勿假定 work_pc 侧状态延续 |
