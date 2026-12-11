# 动画体语料与容器结构

维护基线：2026-12-11（REA s05 轮次，NAS 工作区 `/vol1/1000/mcgs-rea`）。本页记录动画元素体（CAni* 类）的已证语料、容器结构发现与解码纪律；解码器本体留在 REA 工作区 `out/s05-anim/`，不随技能分发。

## 语料来源与规模

| 来源 | 内容 | 位置 |
| --- | --- | --- |
| GUI 原生样本 | 6 kind × 3 对象（单 kind 单动画连接，表达式 ProbeA/ProbeB/ProbeC），复制自 `00-base-resave.MCP` | `in/s05-anim/{3002-CAniBrush,3004-CAniHMove,3005-CAniVMove,3008-CAniPen,3009-CAniSize,300A-CAniTextColor}.MCP` + 根 `manifest.json` + `shots/` |
| 存量预筛（harvest） | Jet 表 blob 扫 CArchive 类标签、sha256(tag+128B) 去重；0x3003 ×166、0x3002 ×98、0x3009 ×73、0x3004 ×24、0x300A ×14、0x3006 ×3、0x3008 ×3、0x3005 ×2 | `in/s05-anim/harvest/manifest.json` + `harvest/rows/*.bin` |
| 公共构件库 | `public_gallery.lib`（字节拷贝，非宿主保存件）等 | `in/s05-anim/vendor/` |

 harvested 预筛只是发现证据，不是解码证明；最终以容器锚定后的逐实例验证为准。

## 容器结构发现（独立终点证据）

0x503a CDrawUnit 与 Component 行对象的子对象区是**长度分帧**结构：

```
基块(count==0) → 基块尾 → 长度分帧子对象表: u32 count | count × (kind | u16 len | payload)
```

实测 91/91 个 0x503a 记录与 150/150 个 Component 行恰好收到容器末尾，故子对象边界显式外生——动画元素的终点可由容器框架独立导出，不依赖同一 body 文法的停点（自证循环已被审查否决并废弃）。

## 解码纪律（7 轮审查沉淀）

- 逐实例独立锚定：每条实例的元素终点必须由容器框架独立导出（`anchors2.derive`，k 为类常量）；**任何一条无独立终点即整轮非零、不打印 PASS**。「每 kind 挑 3 条」的口径不满足逐实例合同。
- 清单身份核验：实例身份按 row/window sha256 逐条比对，不按名称或顺序。
- 负例穷举：全部验收实例跑截断/尾随/坏头/超额声明负例并断言预期拒绝（实测 35,964 / 2,005 / 1,604 / 1,203 全拒）。
- 未验证如实登记：`remaining_in_element=null`，不并入 PASS。

## 当前状态与边界

- 8 kind（0x3002/3003/3004/3005/3006/3008/3009/300A）共 401 实例：**353 条容器锚定、48 条 UNVERIFIED**（0x3002×19、0x3003×1、0x3009×28）。卡点 = 0x503a/0x5013 父记录边界暂无静态证据；取证路线：容器 Ghidra 静态或 work_pc 动态 tracer。
- 0x3006 CAniInput 的 GUI 造样不可行：标准按钮/输入框属性对话框不暴露「按钮输入」复选框；解码走存量行 bin（3/3 已锚定）。
- 颜色类 `stops`/`colors` 换序在语料上不可证伪（`nStops==nColors` 恒成立、字节等长回读一致）；已由 Ctor 证据（`CArray<float>` 0x0048dec0 / `CArray<int>` 0x0048de60，slot2 = archive count then elements）定序，语料无法单方面证伪，已如实标注。
- 43 条「未闭合」记录在 s04 未交付的父记录层（0x503A / 0x5039 / 0x5008 tag==0x10 分支），不在动画体范围。
