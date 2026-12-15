# AiReadLab 界面设计规范（Design Specification）

> 本文档提炼自项目当前已落地的 Logically 风格精读工作台设计系统（源码参考：[styles-reader-logically.css](file:///Users/hanwu/研究生工作/thesis-platform/src/styles-reader-logically.css) 与 [EmbedPdfReader.tsx](file:///Users/hanwu/研究生工作/thesis-platform/src/components/pdf/EmbedPdfReader.tsx)）。  
> **执行原则**：后续每新建页面、抽屉、弹窗或功能模块，动工前必须先阅读本规范，严格复用 Token、字体层级、留白节奏与组件规则，保证全应用视觉语言统一。

---

## 1. 配色系统（Color Tokens）

采用 **Primitive（原始色阶）→ Semantic（语义别名）→ Component（组件映射）** 三层结构，整体基调为**冷中性灰底 + 纯白表面 + 高对比炭黑文字 + 克制的双功能强调色（冰蓝工具态 / 薰衣草紫 AI 态）**。

### 1.1 主色与强调色（Primary & Accents）

| 语义角色 | CSS 变量 | 色值 | 悬停 / 激活色 | 适用场景 |
| :--- | :--- | :--- | :--- | :--- |
| **主要行动色（CTA）** | `--lg-cta-bg` | `#272d2b` | `#18181b` (`--lg-cta-hover`) | 主提交按钮（如「保存论文信息」、快速保存图标按钮），搭配纯白文字 `#ffffff` |
| **工具激活前景色** | `--lg-tool-active-fg` | `#2563eb` | — | 顶部工具栏选中工具图标、弹出层选中项、快捷译文卡片左侧强调条、键盘聚焦环 |
| **工具激活背景色** | `--lg-tool-active-bg` | `#e0ecff` | — | 工具栏激活态底色（选择/抓手/框选/书签/双页/跳转返回） |
| **PDF 文本选区色** | — | `rgba(37, 99, 235, 0.22)` | 深色主题：`rgba(96, 165, 250, 0.34)` | 阅读画布内文本划选高亮 |
| **AI 强调主色** | `--lg-ai-fg` | `#6d28d9` | — | `Ask AI` 胶囊文字/图标、左侧 AI 助手开关激活态、AI 未读角标底色 |
| **AI 强调浅底** | `--lg-ai-bg` | `#ede9fe` | `#e1d8ff` (`--lg-ai-bg-hover`) | `Ask AI` 胶囊背景、顶部 AI 按钮激活底色 |
| **AI 强调边框** | `--lg-ai-border` | `#ddd6fe` | `#c4b5fd` | `Ask AI` 胶囊与 AI 激活按钮描边 |
| **危险 / 删除色** | `--lg-p-red-600` | `#dc2626` | 悬停底色 `#fef2f2` (`--lg-p-red-50`) | 删除批注等破坏性操作按钮 |

### 1.2 背景色与表面层级（Backgrounds & Surfaces）

| 层级 | CSS 变量 | 色值 | 用途 |
| :--- | :--- | :--- | :--- |
| **页面画布底（Backdrop）** | `--lg-canvas-bg` | `#efeff1` | 阅读舞台及内容区大背景（纯平冷中性灰，**禁止使用网格线或纹理底纹**） |
| **主表面（Surface）** | `--lg-surface` | `#ffffff` | 顶部栏、工具栏、右侧面板、PDF 纸张、卡片、弹出层、分段滑块激活态 |
| **左侧边栏表面** | `--lg-sidebar-bg` | `#fbfbfb` | 左侧停靠式 AI 助手抽屉（`.agent-drawer.dock-left`）及同类辅助侧栏 |
| **次级表面（Soft）** | `--lg-p-gray-50` | `#fafafa` | 表单输入框静息底色、译文展示卡片底色 |
| **弱填充槽（Subtle）** | `--lg-subtle-bg` | `#f4f4f6` | 分段 Tab 滑槽轨道、搜索输入框底色、页码输入框、禁用态按钮底色 |
| **中性悬停底（Hover）** | `--lg-hover-bg` | `#ececef` | 浅灰表面上的次级控件悬停反馈 |

> **阅读纸张扩展主题**（仅限 PDF 渲染舞台切换）：
> - 默认纯净白：舞台 `#efeff1` / 纸张 `#ffffff`
> - 护眼米黄：舞台 `#ebe2ce` / 纸张 `#faf5ea`
> - 深色夜间：舞台 `#14171c` / 纸张 `#1e2228`

### 1.3 文字与边框色（Typography & Borders）

| 角色 | CSS 变量 | 色值 | 用途 |
| :--- | :--- | :--- | :--- |
| **一级主文字** | `--lg-ink-primary` | `#18181b` | 页面主标题、正文、批注原文、激活 Tab、主按钮/描边按钮文字 |
| **引用 / 译文正文** | `--lg-p-gray-700` | `#3f3f46` | 划词译文卡片与批注译文内容 |
| **二级辅助文字** | `--lg-ink-secondary` | `#52525b` | 顶栏导航按钮、工具栏静息图标、批注个人笔记、徽章计数 |
| **弱提示 / 元信息** | `--lg-ink-muted` | `#71717a` | 未选中 Tab、页码总数（`/ 17`）、颜色筛选标签、表单 Label、空状态说明 |
| **占位符 / 禁用态** | `--lg-ink-placeholder` | `#a1a1aa` | Input/Textarea placeholder、禁用提交按钮图标 |
| **标准细边框** | `--lg-border` | `#e4e4e7` | 全局 `1px` 模块分割线、卡片边框、弹出层边框、输入控件边框 |
| **极浅内部分割线** | `--line-subtle` | `#ededf0` | 检查器头部底线、弹出层内部分隔、底部输入区顶线 |
| **加强边框** | `--lg-border-strong` | `#d4d4d8` | 控件 hover/focus 状态描边、译文引用块左侧竖线 |

### 1.4 批注荧光色板

- 默认荧光色板（`ANNOTATION_COLORS`）：`#FFF200`（亮黄）、`#66FF00`（荧光绿）、`#FF2E92`（洋红）、`#00E5FF`（青蓝）、`#FF8A00`（亮橙）。
- 颜色圆点外圈统一使用 `1px solid rgba(9, 9, 11, 0.14)`（底部小圆点 `0.18`）防止浅色圆点融进白底。

---

## 2. 字体规范（Typography）

### 2.1 字体族与数字对齐

```css
font-family: "Inter", -apple-system, BlinkMacSystemFont, "PingFang SC", "HarmonyOS Sans SC", "Microsoft YaHei UI", "Segoe UI", sans-serif;
```

- **数字规范**：所有页码（`1 / 17`）、缩放比例、列表计数、徽章数字必须启用 `font-variant-numeric: tabular-nums`，防止翻页或计数变化时横向抖动。
- **字重纪律**：严格控制字重在 **`400`、`500`、`600`** 三档；禁止在普通 UI 中使用 `800 / 900` 极粗字重。

### 2.2 字号、字重与行高阶梯

| 层级 | 字号 (`font-size`) | 字重 (`font-weight`) | 行高 (`line-height`) | 典型应用 |
| :--- | :--- | :--- | :--- | :--- |
| **区域主标题 / 空状态标题** | `13.5px` | `600` | `1.35–1.4` | 空状态引导标题（如「还没有批注或笔记」）、分组标题 |
| **正文 / 表单输入 / 批注原文** | `13px` | `400` | `1.55` | 批注引用原文、表单 `input`/`select`/`textarea` 输入值 |
| **导航 / 控件 / 次级正文** | `12.5px` | `500`（激活态 `600`） | `1.48–1.5` | 顶栏标签、工具栏胶囊按钮、分段 Tab、搜索框输入、批注译文与笔记、快速笔记输入 |
| **辅助说明 / 弹出层小标签** | `12px` | `450–600` | `1.5` | 弹出层 Tab、`Ask AI` 胶囊、颜色筛选文字、空状态副文案、表单普通操作按钮 |
| **微标签 / 元信息** | `11.5px` | `500` | `1.35–1.4` | 表单字段 Label、批注页码与来源、卡片行内动作按钮、译文卡片小按钮 |
| **微徽章 / 计数** | `10.5px–11px` | `500–600` | `1` | 搜索匹配计数（`1/12`）、Tab 数量胶囊、AI 待确认角标、忙碌态小徽章 |

---

## 3. 间距与留白（Spacing & Layout Rhythm）

以 **`4px`** 为原子基准单位（`4 / 8 / 12 / 16 / 20 / 24px`）。

### 3.1 宏观栏位与页面框架

| 区域 | 尺寸与留白规则 |
| :--- | :--- |
| **顶部单行 Chrome 栏** | 高度 `40px`；水平内边距 `0 14px` |
| **二级功能工具栏（三区布局）** | 最小高度 `46px`；内边距 `7px 14px`（窄容器 `<=980px` 降为 `7px 10px`）；左/中/右三区之间保留呼吸感（中间组 `margin: 0 auto`，区距 `10px`） |
| **右侧检查器面板** | 默认宽度 `348px`（收起时 `0px`）；头部与滚动区水平边距统一 `14px` |
| **左侧停靠 AI 面板** | 拖拽调宽区间 `300px–540px`；头部最小高度 `46px`，内边距 `6px 12px` |
| **中央阅读画布** | 纯平 `#efeff1` 留足四周留白，让白纸页面自然呼吸；双侧同时展开时借助容器查询自动收敛工具栏宽度 |

### 3.2 模块与元素内部间距

| 场景 | 间距规格 |
| :--- | :--- |
| **工具栏组内间距** | 图标按钮组内 `2px`；常规按钮/下拉间 `4px–6px`；竖向分割线左右 `margin: 0 4px` |
| **检查器头部** | `padding: 12px 14px 10px`，Tab 轨道与右侧收起按钮间距 `8px` |
| **检查器内容区** | `padding: 12px 14px 16px`；主要区块垂直 `gap: 12px` |
| **筛选控件组** | 搜索行与颜色筛选行垂直 `gap: 10px`；搜索框与导出按钮 `gap: 8px`；颜色圆点之间 `gap: 7px` |
| **卡片列表** | 卡片之间垂直 `gap: 10px` |
| **单张批注卡片内部** | `padding: 11px 12px`；头部底距 `6px`；译文块 `margin-top: 7px; padding: 6px 8px`；笔记 `margin-top: 6px` |
| **底部输入区（Composer）** | 外围 `padding: 10px 14px 12px`（AI 左侧栏内 `10px 12px 12px`）；内部卡片 `padding: 8px 10px`，元素垂直 `gap: 6px` |
| **空状态留白** | `min-height: 220px`，`padding: 28px 16px`，内部元素 `gap: 6px` |
| **表单控件（Info Tab）** | Label 与输入框 `gap: 5px`；双列网格 `gap: 7px–9px` |
| **弹出层（Popover）** | 触发器正下方偏移 `calc(100% + 6px)`；内部轨道外边距 `10px 10px 8px`，列表容器水平内边距 `0 10px 10px` |

---

## 4. 组件样式规则（Component Specs）

### 4.1 圆角体系（Border Radius）

| Token | 数值 | 适用组件 |
| :--- | :--- | :--- |
| `--lg-p-radius-sm` | `6px` | 导航弹出层内部 Tab 滑块、页码输入框、卡片微按钮、下拉菜单项、译文快捷按钮 |
| — | `7px` | 工具栏幽灵图标按钮、缩放下拉框、检查器激活 Tab 滑块、快捷保存小按钮 |
| `--lg-p-radius-md` | `8px` | 顶部栏导航按钮、工作区标签、工具栏描边胶囊、搜索输入框、表单输入与常规按钮、弹出层列表项 |
| — | `9px` | 分段 Tab 滑槽外框（`padding: 3px` 包裹 `6px–7px` 滑块） |
| `--lg-p-radius-lg` | `10px` | 批注卡片、快速译文卡片、常规下拉菜单面板 |
| `--lg-p-radius-xl` | `12px` | 顶部导航/搜索 Popover、底部快速笔记卡、AI 输入框卡片 |
| `--lg-p-radius-full` | `999px` | `Ask AI` 胶囊、颜色筛选圆点、计数与状态徽章 |

### 4.2 阴影体系（Elevation & Shadows）

**核心原则**：不使用重度投影、外发光或毛玻璃（`backdrop-filter: none`），层级优先依靠 `1px solid #e4e4e7` 边界区分，阴影仅用于轻度浮起感：

- **微控件阴影 (`--lg-shadow-xs`)**：`0 1px 2px rgba(9, 9, 11, 0.04)` —— 用于白底描边胶囊、表单次级按钮、输入卡片。
- **卡片静态阴影 (`--lg-shadow-card`)**：`0 1px 2px rgba(9, 9, 11, 0.035)` —— 卡片 hover 时轻升为 `0 2px 8px rgba(9, 9, 11, 0.05)`。
- **分段滑块激活阴影 (`--lg-shadow-tab`)**：`0 1px 3px rgba(9, 9, 11, 0.08), 0 1px 1px rgba(9, 9, 11, 0.04)` —— 让白滑块从 `#f4f4f6` 滑槽中微微浮出。
- **PDF 纸张阴影 (`--lg-shadow-page`)**：`0 1px 4px rgba(9, 9, 11, 0.06), 0 8px 24px rgba(9, 9, 11, 0.04)` —— 保持干净纸感。
- **悬浮弹出层阴影 (`--lg-shadow-popover`)**：`0 12px 32px rgba(9, 9, 11, 0.11), 0 2px 6px rgba(9, 9, 11, 0.05)` —— 用于下拉菜单、目录/搜索 Popover、返回跳转胶囊。

### 4.3 核心组件规范

1. **按钮（Buttons）**
   - **主 CTA 按钮**：高 `32px`（微保存 `26px`），无边框，`#272d2b` 背景 + `#ffffff` 文字，hover 变 `#18181b`。
   - **描边胶囊按钮**（如 `+ 新建批注`、`目录`、`AI 助手`）：高 `30px`，横向内边距 `10px`，`1px solid #e4e4e7`，`#ffffff` 背景，`8px` 圆角，`--lg-shadow-xs`；hover 背景切 `#f4f4f6`、边框 `#d4d4d8`。
   - **幽灵图标按钮**（工具栏图标、折叠按钮）：`28px × 28px`，`7px` 圆角，默认透明无边框；hover 底色 `#f4f4f6`；**工具激活态使用 `#e0ecff` 底 + `#2563eb` 图标**。
   - **AI 胶囊按钮（`Ask AI`）**：高 `26px`，内边距 `0 10px`，`999px` 圆角，`1px solid #ddd6fe`，`#ede9fe` 背景 + `#6d28d9` 文字；激活展开时反转为 `#6d28d9` 底 + `#ffffff` 字。

2. **卡片（Cards）**
   - **批注卡片**：`1px solid #e4e4e7` 边框、`10px` 圆角、`#ffffff` 背景、`--lg-shadow-card`；头部左侧带 `8px × 8px` 高亮色圆点 + `11.5px` 元信息，右侧放置 `24px` 幽灵微按钮；hover 时边框加深为 `#d4d4d8`。
   - **输入框卡片**（底部快速笔记 / AI 对话框）：`1px solid #e4e4e7` 边框、`12px` 圆角、`#ffffff` 背景；内部 `textarea` 透明无边框，聚焦时整卡边框切 `#d4d4d8` 并叠加 `0 0 0 2px rgba(24, 24, 27, 0.05)`。

3. **导航栏与分段切换（Navigation & Segmented Tabs）**
   - **顶部导航条**：单行 `40px` 纯白底 + `1px` `#e4e4e7` 底边框；Tab 为 `28px` 高、`8px` 圆角透明胶囊，当前激活 Tab 使用 `#f4f4f6` 背景 + `1px solid #e4e4e7` 描边（无重阴影）。
   - **工具栏（Toolbar）**：三区水平对齐（左：辅助入口 / 中：核心阅读控件 / 右：搜索与视图控制），必须保持 `overflow: visible` 以防止子菜单/Popover 被裁剪，并用容器查询做窄屏渐进折叠。
   - **分段切换器（Segmented Tabs）**：`#f4f4f6` 背景、`9px` 圆角、`3px` 内边距；未选中文字 `#71717a`，选中项为纯白 `#ffffff` + `#18181b` 文字 + `--lg-shadow-tab`。

4. **无障碍与交互状态**
   - 仅在键盘导航（`:root[data-focus-source="keyboard"]`）下为 `:focus-visible` 控件显示 `outline: 2px solid #2563eb; outline-offset: 1px;`，指针点击不弹出刺眼蓝框；文本输入框聚焦使用 `#d4d4d8` 边框 + `0 0 0 2px rgba(24, 24, 27, 0.05)` 微弱光晕；`input[type="checkbox"]` 固定 `15px × 15px` 无外框。
   - 所有容器动画和尺寸过渡必须响应 `@media (prefers-reduced-motion: reduce)` 禁用动画。

---

## 5. 新页面开发执行清单

每次开发或重构页面时，按以下步骤核对：
1. **读规范**：先通读本文件 [design.md](file:///Users/hanwu/研究生工作/thesis-platform/design.md)，确认新页面所属表面层级（画布 `#efeff1` / 面板 `#ffffff` / 辅助侧栏 `#fbfbfb`）。
2. **复用 Token**：优先引用 `src/styles-reader-logically.css` 中已定义的 `--lg-*` Token（或将全局通用 Token 抽离复用），避免在组件 CSS 中重新发明相近色值。
3. **控制字重与留白**：正文与控件控制在 `400 / 500 / 600`，避免 `800+` 粗字重；保持面板内边距 `12px–16px`、卡片间距 `10px–12px`。
4. **统一组件语法**：导航切换用 `Segmented Tabs`，次级/多选面板收拢进 `Popover`（保持工具栏 `overflow: visible`），AI 入口使用 `#ede9fe / #6d28d9` 薰衣草紫胶囊。
5. **交互与测试**：验证键盘 `:focus-visible`、窄容器不溢出以及前端烟测/类型检查通过。
