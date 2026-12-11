# 变更记录

本项目的版本线跟随**已查证的格式事实与门禁**，不跟随功能数量。每条变更注明证据层级；未验证的内容不进 `已支持`。

## 0.5.8 — 2026-12-11

### 文档：宿主 GUI 自动化 CUA 提权点击经验

- 新增 `skills/mcgs-mcp-editor/references/host-cua-automation.md`：执行侧提权模型（McgsPro `requireAdministrator` → 普通权限 `SendMessage`/`SendInput` 被 UIPI 拦截、全部交互经 CUA 高完整性 daemon；styles `*.ldb` 写入第二门槛；启动恢复提示选「否」）与调度侧实证（A2A 前置检查序列、computer_use 优先 + 人工步骤兜底、进度心跳模式、副本纪律与基线重锚、逐样本截图+表达式回读验收、证据缺口如实标注），附失败模式/根因/处置表。CUA daemon 调用机制标注出处为 work_pc 侧会话（`20261210_115255_ce12c073`），本页只记已证结论。
- `SKILL.md` 按任务读取表 +1 行入口。
- 通道约定固化：操作宿主电脑一律走 A2A（work_pc agent + 其 CUA/computer_use），不走 SSH 远程操控；SSH 仅限文件传输与无 GUI 批处理。

## 0.5.7 — 2026-12-11

### 文档：动画语料、容器结构与纯文件写回（REA s05–s07 轮次沉淀）

- 新增 `skills/mcgs-mcp-editor/references/animation-kinds.md`：8 种动画 kind（0x3002–0x300A）已证语料（GUI 原生 6×3 + harvest 存量）、容器长度分帧结构发现（0x503a/Component：基块→基块尾→u32 count|count×(kind|u16 len|payload)，91/91+150/150 边界显式外生）、逐实例独立锚定的解码纪律（自证循环已被否决并废弃）、48 条 UNVERIFIED 登记与 0x5013 取证开放项。
- 新增 `skills/mcgs-mcp-editor/references/container-writeback.md`：Jet4 纯文件写回能力（13/13 套件 188 断言、等长/变长逐字节复现宿主保存）、七轮独立审查沉淀的发布纪律（O_TMPFILE 匿名 inode + os.link 原子排他提交 + 提交后整镜像读回 + 期望镜像独立导出）、§6 宿主验收步骤（未执行，唯一缺口）与宿主 GUI 自动化环境要点（管理员权限/UIPI、styles ldb 写入、启动恢复提示选「否」）。
- `SKILL.md` 按任务读取表补两行入口；`references/capabilities.md` 维护基线更新为 2026-12-11，能力表补 s05 解码与 s07 写回两行（注明工具留在 REA 工作区、不随技能分发）。
- 附带：`feat/input-bind-empty` 分支（input_bind_empty 0x5025 空输入绑定）已推送远端，与 work_pc 侧提交对齐。

## 0.5.6 — 2026-11-30

### 通道 CSV 工具增强
- `channel_csv_tool.py` 扩展支持 0/1/3/4 全分区与 `只写` 权限，按 `modbusrtuex_str.ui` 7.101 静态类型表补齐 `WB`/`WD`/`DB`/`DD`/`DF`/`BUB`/`BB`/`BD`（修正此前 32 位有符号标签误写为 `DIB` 的问题），并区分「原生 CSV 已验」与「驱动 `.ui` 静态查证」两级证据。
- 放宽变量名校验以兼容真实 MCGS 工程的中文与大小写变量名，支持 UTF-8 / GBK 点表输入与 `--areas` 按区筛选，并保留点表声明的 `地址偏移` 与种子行写法。
- `inspect` 新增按区分块轮询统计（`poll_blocks`：排除 `只写` 通道，按区和最大块长计算读帧块数与跨度）及 0/1/3 区功能码核对提示（`area_notes`）。
- 扩充 `tests/test_channel_csv.py` 覆盖多分区、中文变量名、GBK 点表、`只写` 线圈、`DB`/`DF` 跨宽度重叠与只读区拒绝写入。

## 0.5.5 — 2026-11-30

### 工具与文档
- 新增 `skills/mcgs-mcp-editor/scripts/channel_csv_tool.py`：提供 `ModbusRTU_串口`（7.101）原生 GBK 通道 CSV 的 `inspect` / `generate` / `verify` 工具，支持从仅含 8 条默认 1 区通道的新建子设备原生导出直接生成 4 区保持寄存器（4WUB/4DUB）导入 CSV，并执行跨宽度地址重叠与元数据校验。
- `mcp_tool.py inspect` 在存在 `WndDevice` / `System.ObjData` 表时补充只读设备列表与变量头摘要。
- `references/device-channels.md`、`references/usage.md`、`SKILL.md` 与 `README.md` 补充 11 列 CSV 规范与默认 1 区轮询清理说明。
- 新增 `tests/test_channel_csv.py` 与 `tests/test_inspect.py` 合成测试，CI 增加 `channel_csv_tool.py --help` 冒烟检查。

## 0.5.4 — 2026-11-13

### 逆向可行性实测
- README「进阶：继续逆向 MCGS Pro（推荐 REA）」补充实测数据：166 KB `script.dll` 打开 0.3 s、首次分析 44.6 s、后续查询 18 ms–4 s；34 MB `McgsSetPro.exe` 首次分析超过 MCP 60 s 请求预算且无热缓存，需走离线工程。
- 记录两个坑：请求超时是客户端预算而非分析失败；Ghidra 12.2 起移除 Jython，旧 `.py` headless 脚本需改 Java 脚本或配置 PyGhidra；打开旧工程前先复制副本（版本升级不可逆）。

## 0.5.3 — 2026-11-13

### 仓库结构
- 技能目录迁移为 `skills/mcgs-mcp-editor/`（标准 `<容器>/<技能名>/SKILL.md` 布局）。`npx skills add` 现在直接命中标准位置，不再依赖"标准位置无结果才递归搜索"的回退。
- 同步更新 README（仓库结构树、安装命令、复制路径）、`usage.md` 示例命令、`examples/README.md`、CI 冒烟路径，以及全部测试的 `sys.path`。

## 0.5.2 — 2026-11-13

### 覆盖范围与发布
- README 新增「覆盖范围与迭代」：明确结论来自手头工程副本，不代表 MCGS Pro 全功能（报表/配方/曲线/报警、变量与通道创建等仍缺证据），欢迎按证据分层补 issue/PR。
- README 新增「进阶：继续逆向 MCGS Pro（推荐 REA）」：给出 `open_binary` → `search_procedures`/`analyze_function`/`xrefs`/`trace_feature` → `inspect_pe_resources`/`search_bytes` → Frida/GDB 单字段对照的可执行路线，并声明 REA 输出属未验证材料。
- 新增 skills.sh 安装入口（`npx skills add Babel36acl/mcgs-mcp-editor-skill --skill mcgs-mcp-editor`）；该目录无需提交，安装事件即索引来源。
- `SKILL.md` 描述补充覆盖范围声明与 REA 使用指引；`CONTRIBUTING.md` 增加"以证据为界、欢迎迭代"章节。

## 0.5.1 — 2026-11-13

### 脱敏（去除工程相关信息）
- `acceptance.md`：失败版本代号改为通用描述（内部链接同步为「一次损坏版本的根因」）；移除工程标签、示例画面名、UI 动作原文与具体窗口/记录计数，改为"窗口 +1、记录 +2"等通用描述。
- `variable-ids.md`：示例变量名改为「一个新增整数变量」；工作区文件计数改为"若干副本"。
- `capabilities.md` / `device-channels.md` / `validation.md`：移除内部实验批次标签与指向具体工程交付物的措辞，统一改为"操作者确认/宿主反馈"。
- 全仓库复核：无工程名、画面名、变量名、工程产物哈希、本机路径；保留厂商二进制版本锁哈希与厂商样例统计。

### 依赖说明
- README、`references/usage.md`、`SKILL.md`、`requirements.txt` 增加依赖与 Access ODBC 驱动说明：`inspect` 无需驱动；`patch` 需要 Windows + 与 Python 位数一致的 Access 驱动（ACE/Office 提供，非 pip 包、不可分发）；含 `pyodbc.drivers()` 自检与 `IM002`/`IM014` 等报错对照。
- `CONTRIBUTING.md` 去敏清单补充"画面名、变量名、工程结构计数"。

## 0.5.0 — 2026-11-13

### 文档与仓库
- README 重写：能力矩阵、30 秒适用性判断、快速开始、命令行/退出码参考、FAQ、文档索引；补齐"证据分级"与去敏发布范围。
- 新增 `CONTRIBUTING.md`（含提交前去敏自查）、`CHANGELOG.md`、`examples/`（编辑清单 / 引用清单 / 脚本样例）。
- 新增 GitHub Actions CI（Windows，Python 3.10/3.12/3.14），只跑离线合成测试；原厂机器码测试按环境变量跳过。
- `references/variable-ids.md` 去敏：移除工程代号、样本名与私有产物哈希，改为通用描述。
- `references/capabilities.md`、`validation.md`、`variable-ids.md` 首次随仓库发布。

### 工具
- `mcp_tool.py inspect`：逐窗 `parsed/rejected` 状态、`summary` 分母统计、`complete` 标志；新增 `--require-complete`（退出码 2）与 `--reference-profile` / `--fail-on-reference-mismatch`（退出码 3）。
- 新增 `reference_check.py`：只读检查窗口行/trailer 身份、名称与 ID 唯一性，以及按精确哈希清单定位的窗口导航字段；未知布局记为未覆盖，不自动修补。
- 新增 `shape_geometry.py` + `horizontal_move`：仅 5004/5006 的 92 B 指纹样本，横向原点归一化后比对完整 payload，锁定尺寸/纵坐标/样式/名称。
- `kind_registry`：登记第 22 类 `0x5026 CDrawFlow`（身份成立、无已验证可写布局，全部显式编辑拒绝）；`rectangle` 门禁维持六类。
- 测试：22 类注册表断言、0x5026 全拒绝、`horizontal_move` 门禁与负例、引用检查（一致/不一致/未覆盖/清单过期）合成用例。

## 0.4.0 — 2026-10-17
- 审查字段布局与原生装配证据，同步技能边界；`format.md` 补充 0x5026 身份/布局分离结论与 5039 动作差分样本。
- 通道创建结论由"文件侧成功"修正为"宿主静默丢弃"，明确新地址走宿主原生流程。

## 0.3.0 — 2026-10-16
- `kind_registry`：新增 11 类中的 10 类补齐等长多记录字段分组线索。
- 文档：修正通道创建结论，补充宿主验证边界。

## 0.2.0 — 2026-10-16
- 21 种窗口类型注册表与分级放行；模板窗口复制（`new_windows`）经宿主打开、Ctrl+E、保存重开验收。
- `bytecode_inspect.py`：21 种指令解码、跳转边界与栈类型检查，无需原厂依赖。

## 0.1.0 — 2026-09-07
- 首个公开版本：MCP 窗口记录解析、控件字段校验与补丁、受限 BASIC 条件脚本生成/仿真。
- 许可证切换为 GPL-3.0-or-later。