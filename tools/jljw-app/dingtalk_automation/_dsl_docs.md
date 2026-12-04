# Workflow DSL Authoring Guide

本指南定义任务边界、输入上下文和生成步骤。三份文档作为一个整体使用：先按本 Guide 确定步骤，再查本次涉及的 Schema 节点，最后执行 Final Check and Issue Repair。生成条件节点时使用 Schema §7.4 的固定格式。

阅读约定：

1. Schema 定义 DSL 的合法字段、类型、枚举和拓扑；Guide 和 Final Check and Issue Repair 负责生成步骤与检查。三者对合法性描述不一致时，以 Schema 对应小节为准；构建 issues 与 Schema 冲突时，向调用方报告冲突的 issue code/path、Schema 小节及具体差异，请其核对文档与构建服务版本；不要猜测修法。
2. Schema 中的“生成时/生成格式”是新 DSL 的写法；“兼容/输入兼容”只用于理解已有 DSL 和构建 issues。Guide 和检查清单可从 Schema 允许的写法中选定更稳定的生成格式。
3. 示例中的资源 ID、字段 ID、用户、群和 URL 是占位值，不能直接用于真实流程。step id 可按示例命名，但必须在当前 DSL 内唯一且连接正确。

## 0. Agent 执行入口（每次任务先读）

| 顺序 | 必须做的事 | 无法完成时 |
| --- | --- | --- |
| 1. 理解需求 | 提取业务目标、触发时机、动作顺序、条件和接收人。 | 业务意图不明时指出待确认项，不猜测。 |
| 2. 核对上下文 | 按第 3 节核对本次用到的真实资源、字段能力和输出 Schema。 | 真实 ID、类型或权限未知且无法查询时，返回缺项；不复制示例值。 |
| 3. 检查表达能力 | 对照 Schema 确认节点、条件和拓扑能表达原需求；业务依赖分支冲突选择、Loop 边界或重复项处理时，取得已确认的执行约定。 | 规范不支持或执行语义未确认时，返回限制与需确认的问题，不自行改触发器、动作或条件。 |
| 4. 生成并静态复核 | 先建立 step id 集合及连接，再填写 data；按 Final Check and Issue Repair 的九类检查复核完整 DSL。 | 静态问题未解决时返回缺口，不提交草稿。 |
| 5. 处理构建反馈 | 若收到对应 DSL 的构建 issues，按 code/path/detail 修复有依据的部分，再静态复核完整 DSL。 | issues 对应的 DSL 版本不明，或属于运行环境问题时，返回缺口，不盲目改 DSL。 |

本 skill 定义 DSL 的生成与修复规则。静态检查通过只表示 DSL 已按本文复核；构建也不运行 Python 代码或验证远端 HTTP 接口的实际响应。

术语：**用户**提出并确认业务目标；**调用方**提供本次可用的真实资源与字段上下文，可能与用户是同一人；**服务端**校验、编译 DSL；**宿主**提供实际节点 Schema 和执行能力；**运行时**执行已配置的流程；**编辑器/SDK**提供配置界面与组件定义，其界面能力不自动等于 DSL 能力。

需要执行约定时，可具体询问：“此需求依赖【多个分支同时满足时的选择规则等具体行为】。请提供当前宿主或运行时已确认的实际规则；若无法确认，请由用户决定是否调整为【可由 DSL 明确表达的方案】。”

## 1. Purpose, Priority, and Boundary

你的任务是根据用户业务需求生成一个完整的 `workflow-dsl/v1` 对象；若后续收到对应 DSL 的构建 issues，则根据反馈修复该对象。

本 skill 只覆盖按需求生成 DSL、静态自检和处理该 DSL 的构建 issues，不承担独立审查报告。真实上下文缺失或需求无法表达时，返回具体缺口，不提交貌似可创建的草稿。

| 阶段 | 所需输入 | DSL 产物 |
| --- | --- | --- |
| 首次生成 | 原始业务需求、本次涉及的真实资源和字段上下文 | 静态复核后的完整 DSL。 |
| 收到构建 issues | 对应的完整 DSL、原始业务目标、issues 和修复所需上下文 | 保留业务语义并再次静态复核的完整 DSL。 |

生成与修复必须同时满足以下约束：

1. 保留用户明确给出的业务目标和真实资源标识，不擅自改变触发时机、动作或目标。
2. `Workflow DSL Schema` 中的类型、枚举和拓扑约束是硬边界，不能为了满足需求而生成非法 DSL。
3. 在上述约束内，按 `Workflow DSL Final Check and Issue Repair` 完成静态自检或 issue 修复；本 Guide 的步骤和示例用于指导构造。

业务目标与 Schema 无法同时满足时，返回具体能力缺口，由用户决定是否调整需求。例如用户要求每 5 分钟执行，而 DSL 最小间隔为 10 分钟时，不能擅自改成 10 分钟，也不能生成非法的 5 分钟配置。需求超出受支持节点时同样返回能力缺口，不发明节点类型或字段。

## 2. Quick Start: DSL Contract

真实信息充分、静态检查通过时，供构建的 DSL 必须是一个完整 JSON 对象。下面是可独立通过根结构校验的最小流程：

```json
{"version":"workflow-dsl/v1","name":"每日提醒","trigger":"start","steps":{"start":{"type":"Scheduled","next":null,"data":{"mode":"daily","time":"09:00","timezone":"GMT+08:00"}}}}
```

DSL JSON 要求：

- 不使用 Markdown 代码围栏、解释文字或 JSON 注释。
- `version` 固定为 `workflow-dsl/v1`。
- `name` 必须是非空字符串。
- `steps` 是以 step id 为键的非空对象；step 内不要再写 `id`。
- `trigger` 指向 `steps` 中唯一的 trigger 节点。
- 先收集完整 step id 集合；`next`、`branches[].to` 的字符串值和每个 `loopEntry` 都必须属于该集合。
- `ConditionBranch` 的 `next` 填公共后继 step id，无公共后继填 `null`；分支共 2–8 项，含恰好一个位置不限的 `default`，每项必填 `id`。`to` 填分支入口 step id；省略或填 `null` 表示无分支内部动作。
- `Loop` 必须有 `loopEntry`，循环体末尾不能回指 Loop 或祖先节点。
- 分支执行后的公共动作写在条件节点的 `next`；各分支内部的末端写 `next: null`，不要再显式连接公共动作。
- `SendMessage.to.users` 和 `to.conversations` 若出现，始终使用数组。
- `link` 消息卡片按钮适用于所有触发器；`updateRecord` 和 `flow` 都要求表记录触发器且触发表非空，具体选择规则见 Schema §7.6。
- `updateRecord` 按钮只填写 `action.values`，只能更新触发记录的可写字段；不要填写 `action.sheetId`，即使传入也会被忽略。
- `Scheduled` 不支持 `updateRecord` 或 `flow` 卡片按钮；前置动作选表、Loop 当前项或给 Scheduled 额外添加 sheetId 都不能满足该限制。
- 条件先确认左侧字段的真实类型；日期“等于”使用 `DATE_EQ`，固定日期右值使用数字毫秒时间戳，动态日期使用 ref 对象。
- 只使用 Schema 列出的节点、字段、枚举和值结构。
- 未知的 sheetId、fieldId、viewId、flowId、userId、corpId、群 cid、URL 或密钥不能猜测。

当缺少真实标识时：

- 只有用户明确要求草拟模板时才使用 `SHEET_ID_REQUIRED` 之类的占位符；模板不能直接提交创建。
- 准备构建完整 DSL 时，先要求调用方补充缺失标识，不要为了得到 JSON 而伪造值或输出占位符。
- 不把示例中的 ID、URL、用户或密钥复制到用户流程。
- 提交前再次搜索 `SHEET_ID_REQUIRED`、`FIELD_ID_REQUIRED`、`FLOW_ID_REQUIRED`、`sheet_1`、`staff_1`、`example.com` 等本文示例值；除用户明确要求模板外，出现这些值时停止并核实来源。

## 3. Intent Extraction

先提取意图，再选择节点和构造拓扑，避免先填 data 后返工。

从需求中提取：

- 触发时机。
- 顺序动作。
- 每个动作需要读取和写入的数据。
- 分支条件与默认路径。
- 循环的数据源与循环体。
- 所需的真实资源标识。

一个流程只能有一个 trigger。定时触发不提供表记录上下文，不能引用不存在的触发记录字段。

### Required Context

上下文由调用方提供，或通过调用方实际暴露的查询工具取得。先使用已有上下文，再查询缺失项；没有相应查询能力时返回具体缺失项，不假定某个工具必然存在。以下是输入就绪清单，不是要添加到 DSL 根对象的新字段。每项只需提供本次节点实际用到的内容，不能因某项与本次任务无关而要求补齐整份 SDK 对象：

| 涉及的业务 | 需要的上下文 |
| --- | --- |
| 读写表记录或使用表触发器 | 当前文档内的真实 sheetId；该表字段的 `id`、`latestId`、`name`、`fieldType`，以及相关场景的可见、可用、可写信息。不能仅凭字段类型判断是否可写。 |
| 条件与上游引用 | 真实字段的 `filterOperators`、`outputSchema`，以及上游节点实际声明的输出路径、标量/数组形状；不根据字段名称或示例值猜类型。 |
| 日期比较、赋值或到期触发 | 字段日期格式、业务时区；计算字段的结果类型、是否包含 NOW；到期触发还需要真实 `latestId`。按所用能力补齐，不要求无关字段。 |
| 表单或字段按钮触发 | 目标表内真实的表单 viewId 或按钮 fieldId，以及其用途。 |
| 消息接收人或卡片按钮 | 真实用户 `{userId, corpId}`、群 cid 或已声明类型的 ref；flow 按钮需要触发表可绑定的已启用流程列表，更新按钮需要触发表字段的更新可写性。 |
| HTTP / Python | 真实 URL、参数、输出 sample/schema，以及用户明确提供或可引用的认证信息。输出样本只保留结构，不包含秘密。 |

SDK 的表、字段、视图上下文分别提供 `ISheet`、`IField`、`IView`；字段的 `sceneConfig` 按触发、查询、新增、更新等场景区分可用性。调用方可提供等价的精简上下文，不需要把整份 SDK 对象放入 DSL。组织、文档和当前操作者身份属于服务调用上下文，区别于节点中的 sheetId、接收人 corpId。

核对时至少记录：目标表的真实 sheetId；每个使用字段的 `id`、`fieldType`、相关场景的可用/可写信息；条件所需的 `filterOperators`；每个动态 ref 的上游节点、实际 `outputSchema` 路径及标量/数组形状。`latestId`、日期格式、时区、flowId、viewId、用户和群 ID 按所用功能追加。若调用方只给字段显示名，可以用工具查找当前表内的精确唯一字段，再取得真实 fieldId；不能把显示名直接输出为 fieldId。无法取得动态输出 Schema 时，不能把文档中的示例引用当作已验证路径。

## 4. Scenario Quick Lookup

| 需求 | 节点 | Schema 小节 |
| --- | --- | --- |
| 新记录创建 | `WhenRecordCreated` | 6.1 |
| 指定字段更新 | `WhenRecordUpdated` | 6.2 |
| 记录新增或修改后满足条件；同一记录可重复触发 | `WhenRecordMatchCondition` | 6.3 |
| 日期字段到期 | `WhenRecordTimesUp` | 6.4 |
| 表格按钮点击 | `WhenButtonClicked` | 6.5 |
| 表单提交 | `WhenFormSubmitted` | 6.6 |
| 单次或周期时间 | `Scheduled` | 6.7 |
| 查询记录及查找结果数（`recordCount` 需输出 Schema 声明） | `FindRecords` | 7.1 |
| 新增记录 | `CreateRecord` | 7.2 |
| 更新记录 | `UpdateRecord` | 7.3 |
| 条件路由 | `ConditionBranch` | 7.4 |
| 遍历数组、文本或数字范围 | `Loop` | 7.5 |
| 发送消息 | `SendMessage` | 7.6 |
| 创建群聊 | `CreateGroup` | 7.7 |
| 调用 HTTP 接口 | `HttpRequest` | 7.8 |
| 执行 Python | `Python` | 7.9 |

不要使用 `Start`、`End`、`If`、`ForEach`、`Delay`、`Webhook` 等未注册类型。

## 5. Construction Procedure

### Step 1: Build an Acyclic Topology

先创建完整的 step id 集合，再按下表填写连接。

| 节点 | 连接写法 |
| --- | --- |
| 普通节点 | `next` 填同一段执行路径的后继 step id；本段结束填 `null`。 |
| `ConditionBranch` | `next` 填分支执行后的公共后继 step id，无公共后继填 `null`。各分支的 `to` 填内部入口 step id；无内部动作时省略或填 `null`，包括 `default`。分支末端写 `next: null`。 |
| `Loop` | `loopEntry` 必填循环体入口 step id，不能为 `null`；`next` 填循环结束后的 step id，无后续动作填 `null`。循环体末尾写 `next: null`。 |

每个条件节点有 2–8 个分支，含至少一个普通分支和恰好一个 `default`；`default` 位置不限，其他分支均不满足时才执行。至少一个分支的 `to` 必须指向已有 step；所有分支都省略 `to` 或填 `null`（含两者混用）非法，即使该节点有公共 `next`。单个分支省略 `to` 或填 `null` 时，之后仍继续公共 `next`。

分支与循环容器总嵌套最多 5 层，其中循环最多 2 层；最外层容器计第 1 层。进入分支体或循环体才增加嵌套，公共 `next` 保持当前外层；普通串行节点和 `and/or` 表达式不计入容器层数。

如果业务要求继续执行，但目标节点的信息尚不完整，先补齐节点信息，再生成连接。

所有非 null 的连接必须指向存在的 step。任何 `next`、`branches[].to` 或 `loopEntry` 都不能回到当前节点或祖先节点；Loop 的重复语义由运行时实现，不需要人工添加回边。

### Step 2: Add Data and References

按照 Schema 填写每个节点的 `data`。引用统一写为：

```json
{ "ref": "$.stepId.output.path" }
```

只引用上游节点或系统变量中真实存在的输出。每个节点的字段类型、可用条件及引用路径，直接查看 Schema §6–7 中该节点参数说明后的“输出值”表；例如表记录触发器的字段使用真实 fieldId，查询记录的字段必须先列入 `outputFields`。系统流程配置者可引用 `$.system_node.ownerUserId`。

数字引用以实际输出 Schema 为准：普通数字、进度和评分的标量输出保持字段根路径；只有明确声明且可选的数字子字段才会自动追加 `.number`。隐藏数字子字段的表字段在条件中继续使用字段根引用，结构化字段不能直接作为标量写值。数组及 `[*]` 投影保持数组类型，数字数组只使用 `ANY_OF`、`NONE_OF`、`EXIST`、`UN_EXIST`。

所有字段位置都必须使用调用方提供的 fieldId；不要把可见字段标题当作 fieldId，也不要从标题推测 ID。

先按 Schema §3.7 检查该字段是否支持变量、混排或富文本。固定 sheetId、fieldId、viewId、枚举、Loop 分隔符和范围等配置不接受 ref；支持单个变量不表示支持文字拼接。引用对象不能与固定值混成自定义结构。在支持混排的文本位置使用插值数组：

```json
[
  { "text": "订单：" },
  { "ref": "$.start.order_no" }
]
```

插值数组可用于表格文本写入、文本条件右值（集合操作符 `ANY_OF`、`NONE_OF` 的右值除外，多选、人员等多值字段的包含判断用 `{ option: [...] }`、`{ user: [...] }` 等值列表包装）、表字段链接的 url/text、消息标题和按钮 URL、群名、Loop 文本、HTTP 文本参数及 Python string 参数。它们最终是字符串。消息正文按 SoltText 生成，构建器负责转成 ASL；不要输出底层富文本对象。表格 `richText` 字段的专用写入协议当前尚未开放，不能套用消息正文结构。HTTP JSON body 中的数组保留为 JSON 数据，不参与文本拼接。

### Step 3: Add Conditions

先确定条件的位置，再填写表达式：

| 位置 | 生成要求 |
| --- | --- |
| `ConditionBranch.data.conditions` | 按 Schema §7.4，先生成 `branches`，再为每个非默认分支填写同 id 的条件；条件内所有 `left` 都用 ref 对象。 |
| 记录筛选的 `where` | 当前表字段的 `left` 用真实 fieldId；引用上游输出时用 ref 对象。按条件更新记录时，条件放在 `UpdateRecord.data.target.where`，并设置 `target.type: "match"`。 |

表达式只使用规则、`and` 组、`or` 组三种结构。生成时，`EXIST`、`UN_EXIST` 省略 `right`，其他操作符必须填写 `right`。

从真实字段元数据或上游输出 Schema 确认左侧类型，再从 Schema §4.2 选择该类型支持的 `op` 和匹配的右值。类型不明时补齐元数据，不能从字段标题或右值外观推断。

如果多个普通分支可能同时满足，必须取得该宿主已确认的选择规则，或把条件改写为业务明确要求的互斥条件；不能仅凭分支排列顺序推断执行顺序。若业务依赖 Loop 范围是否包含终点、序号起点或重复项处理，也必须先确认执行约定。

日期“等于”使用 `DATE_EQ`；固定日期右值写数字毫秒时间戳，动态日期用 ref 对象。标量日期比较要求标量右值；日期数组的操作符见 Schema §4.3。当前不支持相对日期和时分秒比较精度，不能把“每次运行的今天”固化成生成时的日期。

`FindRecords` 和 `WhenRecordMatchCondition` 必须提供 `where`；其他节点的可选 `where` 不需要时省略。`where` 不能用 `null`、空对象或空数组表示无条件。

### Step 4: Choose Message Buttons

按按钮点击后要完成的业务选择 `link`、`updateRecord` 或 `flow`，再按 Schema §7.6 的决策表确认触发器、目标和必填字段。按钮放在 `SendMessage.data.buttons`；互斥设置 `exclusiveClick` 放在 `SendMessage.data`，不放进单个按钮。

例如，“每天定时查询待办，发卡片让用户点击后更新查询到的记录”无法用当前 `updateRecord` 卡片按钮表达：它要求表记录触发器，且只能更新触发记录。此时说明限制并请用户确认业务方案；不能擅自换触发器、改成自动更新，或改为跳转按钮后声称需求已完成。

### Step 5: Static Check and Issue Repair

生成或修复完成后，按 Final Check and Issue Repair 的顺序检查：JSON、根字段、节点、引用、条件、拓扑、定时、消息接收人和卡片按钮可用性。构建输入始终是完整 DSL，不是子树或补丁。若收到本次 DSL 对应的构建 issues，按修复协议处理；修改后重新检查完整 DSL。创建或发布阶段的异常不靠改 DSL 掩盖。

### 构建反馈边界

只有与当前 DSL 对应的构建 issues 才能作为修复依据；静态检查不能证明服务端构建通过。修复对象始终是原 DSL，不是编译产物。环境、保存或发布错误应按其原始错误处理，不改写 DSL 来掩盖。

不要通过删除业务动作、把条件改成恒真、把接收人改成任意用户等方式“消除”错误。

## 6. Minimal Complete Example

完整流程结构示例（含占位 ID，不可直接创建）：新记录的金额不小于 1000 时通知流程配置者，否则结束。假设已确认数值字段的真实 fieldId 为 `amount`；实际使用时替换表 ID 和字段 ID，不能从字段标题推测 ID。

```json
{
  "version": "workflow-dsl/v1",
  "name": "大额记录通知",
  "trigger": "start",
  "steps": {
    "start": {
      "type": "WhenRecordCreated",
      "next": "branch",
      "data": {
        "sheetId": "SHEET_ID_REQUIRED",
        "mustHaveFields": "amount"
      }
    },
    "branch": {
      "type": "ConditionBranch",
      "next": null,
      "branches": [
        { "id": "high", "to": "notify" },
        { "id": "default", "to": null }
      ],
      "data": {
        "conditions": {
          "high": { "left": { "ref": "$.start.amount" }, "op": "GTE", "right": 1000 }
        }
      }
    },
    "notify": {
      "type": "SendMessage",
      "next": null,
      "data": {
        "title": "收到大额记录",
        "content": [
          { "text": "金额：" },
          { "ref": "$.start.amount" }
        ],
        "to": {
          "users": [
            { "ref": "$.system_node.ownerUserId" }
          ]
        }
      }
    }
  }
}
```


# Workflow DSL Schema

本段落是 `workflow-dsl/v1` 合法字段、类型、枚举和拓扑的唯一规范来源。“生成时/生成格式”用于新 DSL；“兼容/输入兼容”只用于理解已有 DSL 和构建 issues，不授权生成端采用兼容写法。

本节的“节点形状示例”只说明单个 Step 的字段形状，不是可创建的完整 workflow。示例中的 step id、资源 ID、字段 ID、用户、群和 URL 都是结构占位；供构建的完整 DSL 必须使用已确认的真实值，并补齐示例里引用的所有目标 step。新生成时只采用规范写法；标为兼容的输入形式用于理解已有 DSL 和构建 issues，修复后也优先采用规范写法。

## Quick Navigation

§1–2 是根对象与通用 Step；§3.1–3.7 是值、ref 与字段能力；§4.1–4.3 是条件；§5.1–5.3 是拓扑；§8 是全局校验。各节点的参数、输出值和节点形状示例在对应小节，先看参数表再看示例：

| Trigger | Action |
| --- | --- |
| §6.1 `WhenRecordCreated` | §7.1 `FindRecords` |
| §6.2 `WhenRecordUpdated` | §7.2 `CreateRecord` |
| §6.3 `WhenRecordMatchCondition` | §7.3 `UpdateRecord` |
| §6.4 `WhenRecordTimesUp` | §7.4 `ConditionBranch` |
| §6.5 `WhenButtonClicked` | §7.5 `Loop` |
| §6.6 `WhenFormSubmitted` | §7.6 `SendMessage` |
| §6.7 `Scheduled` | §7.7 `CreateGroup` |
|  | §7.8 `HttpRequest` |
|  | §7.9 `Python` |

## 1. Root Object

```ts
interface WorkflowDSL {
  version: "workflow-dsl/v1";
  name: string;
  description?: string;
  trigger: string;
  steps: Record<string, Step>;
}
```

| 字段 | 必填 | 约束 |
| --- | --- | --- |
| `version` | 是 | 固定为 `workflow-dsl/v1`。 |
| `name` | 是 | 非空字符串。 |
| `description` | 否 | 流程说明。 |
| `trigger` | 是 | `steps` 中唯一 trigger 节点的 step id。 |
| `steps` | 是 | 非空对象，key 为唯一 step id。 |

## 2. Step Object and Supported Types

所有节点共用以下 Step 字段。第 6–7 节的参数表列出各节点特有的 `data` 字段，以及 `ConditionBranch`、`Loop` 的专有连接字段。

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `type` | string | 是 | 只能使用本节列出的 trigger/action 类型。 |
| `name` | string | 否 | 节点名称。 |
| `description` | string | 否 | 节点说明。 |
| `next` | string（step id）或 `null` | 否；`ConditionBranch` 生成时是 | 普通后继；条件节点中表示分支结束后的公共后继。 |
| `branches` | 分支对象数组 | `ConditionBranch` 时是 | 每项有必填 `id` 和可选 `to`；完整约束见 7.4。 |
| `loopEntry` | string（step id） | `Loop` 时是 | 循环体入口，不能为 `null`；完整约束见 7.5。 |
| `data` | object | 是 | 节点参数，字段及条件必填规则见第 6–7 节。 |

生成时 step id 只写在 `steps` 的 key 中，step 对象内不写 `id`。输入兼容：服务端接受与 key 完全一致的内联 `id`。

`branches` 只允许出现在 `ConditionBranch` 且必须是数组；`loopEntry` 只允许出现在 `Loop` 且必须是非空的已有 step id。不要输出 `Start`、`End` 等隐式节点；连接规则见第 5 节。

合法 trigger：`WhenRecordCreated`、`WhenRecordUpdated`、`WhenRecordMatchCondition`、`WhenRecordTimesUp`、`WhenButtonClicked`、`WhenFormSubmitted`、`Scheduled`。

合法 action：`FindRecords`、`CreateRecord`、`UpdateRecord`、`ConditionBranch`、`Loop`、`SendMessage`、`CreateGroup`、`HttpRequest`、`Python`。

## 3. Value Language

### 3.1 Primitive and Ref

```ts
type Primitive = string | number | boolean | null;
type RefValue = { ref: string };
```

普通 ref 只能包含 `ref`，不接受 `title` 或其他 key。`SendMessage.title` 的混排数组也遵守此约束（见 7.6）；正文完整 SoltText 的格式见 3.6：

```json
{ "ref": "$.start.title" }
```

不要写运行时 ASL 表达式，例如 `${@("...")}`；编译器会把 DSL ref 转成运行时表达式。

HTTP JSON body 中只有精确的 `{ ref }` 对象作为引用转义；携带其他 key（包括 `title`）的对象保持普通 JSON。HTTP/Python 输出 sample 中，`{ ref, title }` 也按普通 JSON 样本处理。

### 3.2 Text Values

普通文本值：

```ts
type TextValue = string | number | boolean | RefValue;
```

插值文本：

```ts
type InterpolatedTextPart = { text: string | number | boolean } | TextValue;
type InterpolatedTextValue = TextValue | InterpolatedTextPart[];
type InterpolatedStringValue = string | RefValue | InterpolatedTextPart[];
```

插值数组必须非空，依次拼成一个字符串；`{text}` 和裸数字/布尔值都转成文本，`{ref}` 由构建器展开为运行时引用。单独的 ref 保留变量绑定，不手工拼写运行时表达式。`InterpolatedStringValue` 的单值只接受字符串/ref，数字和布尔值只能作为数组中的文本片段。在允许单值的 `InterpolatedTextValue` 位置，数组外的单个数字/布尔值按原类型写入，不参与拼接；生成端优先直接写字符串。

这些是纯文本能力，不是富文本：不接受 `mention`、`composite`、`bold`、HTML/ASL 对象。换行仍是文本。支持位置见第 3.7 节；类型写为普通 `string` 的配置字段并不自动支持 ref 或混排。

示例：

```json
[
  { "text": "负责人：" },
  { "ref": "$.start.owner" }
]
```

### 3.3 Field Values

写入表字段或作为条件右值时可使用以下值结构。实际值必须匹配目标字段的类型；作为条件右值时，还必须满足第 4.2 节对应操作符的约束。日期优先生成数字毫秒时间戳；只有已明确日期类型的位置才允许将整数数字字符串归一化为 number，不接受任意日期文本。

生成时字段 key 必须使用真实 fieldId。服务端输入兼容：字段解析只在当前 sheet 内字段显示名精确且唯一时允许绑定；重名或与其他字段 ID 冲突时仍返回 `unknown_field_id`。这一兼容不授权生成端把字段显示名当作 fieldId 输出。

```ts
type FieldValue =
  | Primitive
  | RefValue
  | InterpolatedTextPart[]
  | { text: string }
  | { string: string }
  | { number: number | RefValue }
  | { date: number | `${number}` | RefValue }
  | { user: UserValue }
  | { group: string | string[] | RefValue }
  | { department: string | string[] | RefValue }
  | { option: string | string[] | RefValue }
  | { link: { url: InterpolatedStringValue; text?: InterpolatedStringValue } };
```

用户值：

```ts
type UserIdValue = { userId: string; corpId: string };
type UserValue =
  | string
  | UserIdValue
  | Array<string | UserIdValue>
  | RefValue;
```


每个 wrapper 对象只能包含一个顶层 key。`{ text: string }`、`{ string: string }` 等价于裸字符串；`{ number: number | RefValue }` 等价于裸数字或 ref，目标字段类型和引用类型仍须匹配。数值条件右值中的 ref 编译到 `value.number`，表记录数字对象只有在字段元数据与节点输出 Schema 均确认时才自动取 `.number`。number 固定值必须有限，`{ number: "10" }` 不接受。这些兼容只用于字段值和普通条件右值，不转换任意 JSON。生成端优先使用裸值。示例：

```json
{
  "title": "已完成",
  "due_at": { "date": 1787878800000 },
  "owner": { "user": { "userId": "staff_1", "corpId": "ding_x" } },
  "status": { "option": "完成" },
  "link": { "link": { "url": "https://example.com", "text": "详情" } }
}
```

`CreateRecord.values`、`UpdateRecord.values` 和消息按钮 `action.values` 共用这套规则。文本字段（`text`、`primaryDoc`、`email`、`idCard`、`telephone`、`barcode`）可直接写插值数组，构建为 `value.string`。链接字段的 `link.url` 和 `link.text` 分别允许字符串、ref 或插值数组，分别写入 `value.link.url/text`；它们是链接数据，不是消息正文的富文本片段。

数组的含义由字段位置决定：裸插值数组合成一个文本值；`{option: [...]}`、`{user: [...]}`、`{group: [...]}`、`{department: [...]}` 则保留为多值集合。不能用裸插值数组给数字、布尔、日期、人员、多选或其他非文本字段赋值；不能把 SoltText 正文片段当作表字段值。

表格的 `richText` 字段在底层编辑器使用独立的 `value.richtext: string`（`ding_notable_markdown`）协议。当前 DSL 的 `FieldValue` 尚无对应输入，`compileFieldInputValue` 也不生成该槽位；消息正文的 ASL 转换不适用于它。需要保留表格富文本格式、附件或关联记录写入结构时，返回当前 DSL 的能力缺口，不把它们自动降为文本或自造 wrapper。只读、同步或扩展字段仍受可写性限制。

日期字段赋值优先写 `{ "date": 1787878800000 }` 或日期 ref。已知目标为日期字段时，裸数字、整数数字字符串会归一化为 `{ date: number }`；显式 `{ date }` 内的整数数字字符串也会转为 number。普通文本、选项字段中的数字样式字符串保持原类型。

目标明确要求标量数字时，若来源为表记录或其 Loop 项，且表字段元数据与节点输出 Schema 均确认该字段是 `{ number: number, text: string }`，裸字段 ref 会自动补 `.number`（如 `$.start.amount` → `$.start.amount.number`）。不对任意 HTTP/Python 对象推断，不把数组取首项；显式 `.number` 仍可直接使用。

来源范围为 `WhenRecordCreated`、`WhenRecordUpdated`、`WhenRecordMatchCondition`、`WhenRecordTimesUp`、`WhenButtonClicked`、`WhenFormSubmitted`、`FindRecords`，以及可追溯到这些节点的 `Loop` 当前项。来源类型符合范围后，仍须满足上述元数据和标量输出约束。新增表记录节点时需同步评估此范围。

`{ boolean: ... }` 是编译后的字段写入结构，本次未作为 DSL 输入别名开放；布尔字段的固定值直接写 `true` / `false`。当前 checkbox 的裸 ref 虽能通过通用 FieldValue 语法校验，编译仍回落到 `value.string`，尚未对齐编辑器使用的 `value.boolean`；动态复选框写入先作为能力缺口处理，不能把通用 ref 语法视为已完成该字段的协议支持。

写入时按目标字段的日期格式和时区生成文本，保留该格式包含的时分秒；纯日期格式只保留日期。缺省时区为 `Asia/Shanghai`，未提供格式时使用 `yyyy-MM-dd HH:mm:ss`。不按服务器本地时区转换。赋值仅适用于可写的 `date` 字段，创建时间、更新时间和日期计算字段仍是只读字段；日期比较与日期赋值是两种不同的值协议。

### 3.4 Receivers

消息用户接收人：

```ts
type StaffReceiverValue = UserIdValue | RefValue;
type ReceiverValue = StaffReceiverValue;
```

群接收人：

```ts
type ConversationReceiverValue =
  | { group: string }
  | RefValue;
```

`SendMessage.to.users` 和 `to.conversations` 始终是数组，即使只有一个接收人。

建群的 `ownerUserId`、`memberUserIds`、`managerUserIds`，以及 Python 的 `userId` / `userIdList` 参数要求原生 staffId；这些位置仅使用 `{ userId, corpId }` 或 ref。

### 3.5 Reference Scope

输出字段、类型和引用示例在第 6–7 节各节点的参数说明后列出。表中的 step id 仅为示例，实际引用应换成 `steps` 中对应的 key；字段路径只能使用最终节点 `outputSchema` 声明的属性。系统变量如 `$.system_node.ownerUserId` 不属于任何节点的输出。

只能引用连接路径上游节点的输出，不能引用当前节点自身或下游节点。触发器的 `where` 也不能引用自身输出；需要比较触发记录的两个字段时，在触发器后添加 `ConditionBranch`，用两个指向该触发器字段的 ref 比较。

“上游”按 `next`、`branches[].to`、`loopEntry` 的连接关系判断，不按 `steps` 对象的书写顺序判断。分支之间不能互相引用内部节点；公共 `ConditionBranch.next` 不能直接引用某一分支内部动作的输出。`Loop.next` 也不能直接引用循环体内部动作的输出；不要把它假定为最后一次迭代结果或汇总结果。

### 3.6 SoltText Values（消息富文本）

`SendMessage.content` 支持富文本片段数组：数组非空，每个片段必须恰好是以下四种之一，不允许多余 key（违规返回 `empty_solt_text` / `invalid_solt_text`）。示例：

```ts
type SoltTextValue = Array<
  | { text: string | number | boolean }                                          // 纯文本，`\n` 表示换行
  | { ref: string; title?: string }                                              // 变量引用
  | { composite: { id: string; fields: Array<{ ref: string; title: string }> } } // 复合字段组
  | { mention: { openDingtalkId: string; name: string } }                        // @提醒成员
>;
```

```json
[
  { "text": "任务已完成\n" },
  { "ref": "$.start.title", "title": "标题" },
  { "mention": { "openDingtalkId": "od_123", "name": "张三" } }
]
```

构建阶段会将正文转换成 SDK 要求的 `{asl, variable, composite, link}` 对象：文本及换行生成 ASL，ref 生成变量标签与变量配置，composite 生成复合字段配置，mention 经身份解析生成提醒节点。纯文本、数字、布尔值和单个 ref 也走这套转换，无须调用方提供最终 ASL。

同一 `composite` 的所有字段必须引用同一个上游 `FindRecords` 节点的记录列表字段，例如 `$.find.records[*].owner`。多个查找节点的结果可分别放入各自的组合变量。触发器字段使用普通变量片段，例如 `{ "ref": "$.start.rowCreator" }`。来源无效时返回 `invalid_composite_source`，错误路径指向对应的 `fields[i].ref`。

DSL 当前只开放上面的四类语义片段。它不接收任意 ASL/HTML，也未定义粗体、斜体、图片或自定义超链接片段；不能因为底层消息编辑器支持更多格式，就给 DSL 增加未定义的属性。文本中的 Markdown 标记不会由此转换器解析成格式。当前构建器生成的 `link` 配置为空数组。

### 3.7 Field Capability Matrix

下表描述 DSL 输入及其构建目标；“ref”表示该位置可绑定一个合法、类型相容的变量，“混排”表示第 3.2 节的文本插值。Schema 中的 `string` 只是存储类型：必须同时检查节点编译器和实际编辑器，不能据此推断动态能力。SDK 的 FCInput/FCTextarea 支持文字加变量；数字、人员、群和选项选择器的变量绑定不等于文本拼接。

所有节点的 `type/name/description`、根对象元信息、step key、`next/loopEntry/branches[].id/to` 都是静态配置。枚举、资源 ID、字段 ID、对象 key 及下面标为“否”的字段不能用 ref 或插值数组代替。值为集合的数组与混排数组分别按各自定义处理。

| Trigger 节点及字段 | DSL 类型及构建目标 | ref | 混排 | 富文本 |
| --- | --- | --- | --- | --- |
| `WhenRecordCreated.sheetId/mustHaveFields` | 固定 string，后者为单个 fieldId | 否 | 否 | 否 |
| `WhenRecordUpdated.sheetId/updatedFields` | 固定 string / 非空 fieldId[]；字段列表构建为 `{id}[]` | 否 | 否 | 否 |
| `WhenRecordMatchCondition.sheetId` | 固定 string | 否 | 否 | 否 |
| `WhenRecordTimesUp.sheetId/timeFieldId/fieldType` | 固定 string；fieldType 受枚举及元数据限制 | 否 | 否 | 否 |
| `WhenRecordTimesUp.timer.*` | period/timeType 为固定枚举；offset/hour/minute 为整数，兼容规则见 6.4 | 否 | 否 | 否 |
| `WhenButtonClicked.sheetId/buttonFieldId` | 固定 string | 否 | 否 | 否 |
| `WhenFormSubmitted.sheetId/formViewId` | 固定 string；formViewId 构建为 viewId | 否 | 否 | 否 |
| 上述表触发器的 `where` | Condition 对象；left 为 fieldId/ref，right 按左值类型选择 | 仅操作数 | 仅文本 right | 否 |
| `Scheduled` 全部 data 字段 | 各模式的固定枚举、日期时间字符串、时区字符串、整数或整数列表；兼容规则见 6.7 | 否 | 否 | 否 |

触发器没有可引用的前置动作；其 where 中不能引用自身记录输出。涉及同一触发记录两个字段的动态比较，应在后续 `ConditionBranch` 中表达。

| Action 节点及字段 | DSL 类型及构建目标 | ref | 混排 | 富文本 |
| --- | --- | --- | --- | --- |
| `FindRecords.sheetId/outputFields/terminateIfNotFound` | 固定 string / 非空 fieldId[] / boolean | 否 | 否 | 否 |
| `FindRecords.where`、`UpdateRecord.target.where` | Condition 对象；left 为 fieldId/ref，right 按左值类型选择 | 仅操作数 | 仅文本 right | 否 |
| `CreateRecord.sheetId`、`UpdateRecord.sheetId` | 固定 string | 否 | 否 | 否 |
| `CreateRecord.values`、`UpdateRecord.values` | fieldId 到 FieldValue 的非空映射；按字段类型写入对应槽位，见 3.3 | 值可引用，须符合字段类型 | 仅文本值、link.url/text | 无表格 richtext 输入 |
| `UpdateRecord.target.type/step` | 固定枚举 / 上游 step id | 否 | 否 | 否 |
| `UpdateRecord.target.rowId` | string 或 ref，构建为记录 ID | 是 | 否 | 否 |
| `ConditionBranch.conditions` | branch id 到 Condition 的映射；所有 left 必须是 ref | 仅操作数 | 仅文本 right | 否 |
| `Loop.mode/separator` | 固定枚举 / 非空字符串；separator 可为空格 | 否 | 否 | 否 |
| `Loop.start/end/step/maxRuns/allowDuplicate` | 固定安全整数 / boolean；范围及模式限制见 7.5 | 否 | 否 | 否 |
| `Loop.items` | 整体数组 ref，或 primitive/ref 元素数组；构建为 loopArray | 是，包括数组元素 | 否，保留集合 | 否 |
| `Loop.text` | InterpolatedTextValue，构建为 loopString | 是 | 是 | 否 |
| `SendMessage.title` | InterpolatedTextValue，构建为字符串 | 是 | 是 | 否 |
| `SendMessage.content` | 可省略；TextValue、null 或 SoltText；构建为 ASL 对象 | 是 | 按 SoltText 四类片段 | 是，范围见 3.6 |
| `SendMessage.to.users/to.conversations` | 用户/群值与 ref 组成的数组；保留接收人集合 | 数组元素可引用 | 否 | 否 |
| `SendMessage.sender.type/exclusiveClick` | 固定 person / boolean；exclusiveClick 字符串兼容见 7.6 | 否 | 否 | 否 |
| `SendMessage.buttons[].id/name/color/onceClick/clickedButtonName` | 固定字符串、枚举或 boolean；onceClick 字符串兼容见 7.6 | 否 | 否 | 否 |
| 按钮 `action.type/flowId` | 对应 action 的固定枚举或资源 ID | 否 | 否 | 否 |
| 按钮 `action.url` | InterpolatedStringValue，构建为 action.linkAddress | 是 | 是 | 否 |
| 按钮 `action.values` | 与 UpdateRecord.values 相同，目标固定为触发记录 | 同表字段值 | 仅文本值、link.url/text | 无表格 richtext 输入 |
| `CreateGroup.title` | InterpolatedTextValue，构建为群名字符串 | 是 | 是 | 否 |
| `CreateGroup.ownerUserId/memberUserIds/managerUserIds` | 单个用户值 / 用户值数组；编译为用户 ID 参数 | 是，列表按元素引用 | 否 | 否 |
| `CreateGroup.settings.*` | 固定 boolean，构建为 SDK 的 ON/OFF 字符串 | 否 | 否 | 否 |
| `HttpRequest.url/query.* /headers.* /body.fields.* /apiSecret` | InterpolatedTextValue；query、headers、表单字段的 key 固定 | 是 | 是 | 否 |
| `HttpRequest.body.value` | JSON 对象；嵌套的精确 `{ref}` 转引用后序列化 | 嵌套值可引用 | 否，数组仍为 JSON 数组 | 否 |
| `HttpRequest.timeout` | 整数或数字 ref；整数串兼容及范围见 7.8 | 是 | 否 | 否 |
| `HttpRequest.method/body.contentType/response.format/response.sample` | 固定枚举或静态 JSON 样本 | 否 | 否 | 否 |
| `Python.params[].value`（string） | InterpolatedTextValue，构建为字符串参数 | 是 | 是 | 否 |
| `Python.params[].value`（number/boolean/date-time） | 对应类型固定值或 ref；date-time 的毫秒值构建为日期字符串 | 是 | 否 | 否 |
| `Python.params[].value`（userId/userIdList/conversationId） | 用户/会话类型值或 ref；固定对象转换规则见 7.9 | 是，列表也可整体引用 | 否 | 否 |
| `Python.code/params[].name/params[].type/output.*` | 固定代码、参数名、类型或输出模型/样本 | 否 | 否 | 否 |

Python 的 boolean 参数在 SDK 编辑器中使用固定选项，但 DSL 已支持布尔 ref 并写入布尔参数绑定；不能单凭界面没有变量按钮就否定这项编译能力。CreateGroup 完整节点 inputSchema 由宿主提供，本地配置组件不足以证明所有宿主版本一致；业务依赖宿主特有字段时，必须由调用方提供已确认的实际节点 Schema，否则返回缺口。构建时还会使用实际节点 Schema 校验。

## 4. Conditions

### 4.1 Canonical AST

一个条件（`Condition`）必须是对象，且只使用以下一种结构：

| 结构 | 允许的字段 | 约束 |
| --- | --- | --- |
| 规则 | `left`、`op`、`right` | `left` 和 `op` 必填；生成时 `EXIST`、`UN_EXIST` 省略 `right`，其他操作符必填 `right`。 |
| 全部满足 | 只有 `and` | 值为非空条件数组，每一项都是合法条件。 |
| 任一满足 | 只有 `or` | 值为非空条件数组，每一项都是合法条件。 |

组合可以嵌套。一个对象内不能混合规则字段、`and`、`or`，不能添加表中未列出的字段。

按条件的位置确定 `left`：

| 位置 | `left` 写法 |
| --- | --- |
| 记录筛选的 `where` | 当前表字段用 fieldId 字符串；上游输出用 ref 对象。 |
| `ConditionBranch.data.conditions[branchId]` | 必须是 ref 对象，包括所有嵌套规则。完整结构见 7.4。 |

下面只展示记录筛选的 `where` 表达式，假设 `amount` 是当前表的数值字段 ID：

```json
{ "left": "amount", "op": "GTE", "right": 1000 }
```

引用上游输出必须使用 `{ "ref": "$.start.fieldId" }`，不能直接使用路径字符串。可选 `where` 不需要时省略；不能填写 `null`、空对象或空数组。

### 4.2 Operators

以下是 DSL 操作符全集。选择时必须同时符合左侧字段的真实类型和该字段支持的筛选操作符；若元数据提供 `filterOperators`，从其与本节全集的交集中选择，左侧为当前表 fieldId 时 `op` 必须在该字段声明的 `filterOperators` 内。字段类型来自字段元数据或 ref 对应的上游输出 Schema，不能根据右值是数字、字符串或 ref 来反推左侧类型。

```text
EQ NE CONTAIN EXCLUSIVE EXIST UN_EXIST
GT LT GTE LTE
DATE_EQ BEFORE AFTER NOT_AFTER NOT_BEFORE
ANY_OF NONE_OF
```

生成时，`EXIST`、`UN_EXIST` 省略 `right`；其他操作符必须提供与左侧类型及操作符匹配的 `right`。

文本比较的 `right` 可使用插值数组，构建成一个字符串；`ANY_OF`、`NONE_OF` 不支持该写法，多选、人员等多值字段的包含/不包含判断改用值列表包装（如 `{ "option": ["A", "B"] }`、`{ "user": [...] }`、`{ "group": [...] }`、`{ "department": [...] }`）。数字、日期、布尔及其他非文本比较不能使用此写法。条件对象、`and/or` 数组、`op` 和字段选择本身不是文本，不能拼接；`left` 的合法形状仍是 fieldId/ref（ConditionBranch 只接受 ref）。

#### Person Conditions

表示固定人员时，右值使用 `{ "user": { "userId": "<staffId>", "corpId": "dingxxxxxxxx" } }`，多人使用非空对象数组。`userId` 是所属企业内的 staffId，`corpId` 是该人员所属企业 ID。显式 `user` 包装内不要写裸字符串或字符串数组。人员变量使用顶层 `{ "ref": "..." }`。

```json
{
  "left": "<ownerFieldId>",
  "op": "ANY_OF",
  "right": {
    "user": [{ "userId": "staff_001", "corpId": "dingxxxxxxxx" }]
  }
}
```

人员变量使用顶层 `{ "ref": "$.start.<ownerFieldId>" }`，不要写成 `{ "user": { "ref": "..." } }`。查找人员引用如 `{ "ref": "$.find.records[*].owner" }`、人员数组 Loop 当前项引用如 `{ "ref": "$.loop.item" }`，继续由既有引用校验检查路径、上游作用域和输出 Schema。`EXIST`、`UN_EXIST` 不要求人员右值。

编译器在字段 ID 归一化后、人员身份解析前，只检查右值显式 `{ user: ... }` 包装的内部格式，不根据左值字段或引用类型要求添加 `user` 包装，也不在该格式校验中判断左右值类型是否匹配。该校验覆盖触发条件、`FindRecords.where`、`UpdateRecord.target.where` 和 `ConditionBranch`，错误返回具体 `right.user` 或数组元素路径。

该格式校验无需字段元数据；没有 `user` 包装的右值继续使用既有通用类型与引用校验。因此，它不会拦截省略 `user` 包装的错误人员字符串，生成端仍应按上述协议表达固定人员。

#### Date Conditions

日期语义可由字段的 `fieldType`（`date`、`createdTime`、`updatedTime`）或标量输出 Schema 的 `@render.code = ding_date` 确认。带日期标记的输出即使基础 `type` 是 `string` 或 `number`，仍按日期条件处理。

对于标量日期字段，包括日期、创建时间、更新时间，以及输出类型明确为日期的计算字段，使用以下日期操作符：

| 条件含义 | `op` |
| --- | --- |
| 日期等于 | `DATE_EQ` |
| 早于 | `BEFORE` |
| 晚于 | `AFTER` |
| 不晚于 | `NOT_AFTER` |
| 不早于 | `NOT_BEFORE` |

日期“等于”必须使用 `DATE_EQ`，不能用通用 `EQ` 代替。日期是否为空仍使用字段支持的 `EXIST` / `UN_EXIST`，省略 `right`。

日期比较的右值只接受以下结构，生成时优先直接使用数字或 ref：

| 右值来源 | DSL `right` 示例 | 约束 |
| --- | --- | --- |
| 固定日期 | `1788710400000` | 有限整数，绝对值不超过 `8640000000000000`，单位为毫秒；支持 `0` 和负数。优先生成 number，不传秒级时间戳或日期文本。 |
| 动态日期 | `{ "ref": "$.start.due_at" }` | 引用真实上游的标量日期或数值毫秒时间戳输出；带 `ding_date` 标记的 string 输出也合法。普通文本、布尔值、对象、数组不能作为标量日期右值，来源类型无法确认时补齐上下文。 |
| 显式日期 wrapper | `{ "date": 1788710400000 }` 或 `{ "date": { "ref": "$.start.due_at" } }` | wrapper 内遵守同一时间戳/ref 约束；整数数字字符串可归一化为 number。wrapper 不会把 `EQ` 自动变成 `DATE_EQ`。 |

`DATE_EQ` 默认按天比较。固定日期应先依据已确认的业务时区换算为毫秒时间戳；当前 DSL 日期条件没有 `precision` 或 `timezone` 字段，不自行扩展规则结构。

当前不支持相对日期、`FROM_NOW`、`DATE_BETWEEN` 或时/分/秒比较精度。每次运行都判断“今天/明天”的需求不能冻结成生成 DSL 时的一次性时间戳；“15:30 前”也不能声称与默认按天比较等价。需要这类语义时先明确能力缺口，不向 DSL 塞入 `relative`、`precision`、`extraTimestamp` 等运行时字段。

以下示例假设 `due_at` 是日期字段 ID，`start.due_at` 是上游日期字段输出。`FindRecords.data.where` 或 `UpdateRecord.data.target.where` 中的日期条件：

```json
{ "left": "due_at", "op": "DATE_EQ", "right": 1788710400000 }
```

同一记录筛选位置，右值引用上游日期：

```json
{ "left": "due_at", "op": "NOT_BEFORE", "right": { "ref": "$.start.due_at" } }
```

已有 normalization 会将日期条件的 `"1788710400000"`、`{ "date": "1788710400000" }` 转为对应数字形式，生成端仍优先输出 number。`EQ + "1788710400000"` 和 `EQ + 1788710400000` 用于日期字段时都报错：操作符选择涉及比较语义，不能自动替换。转换不猜测日期文本、不将秒乘以 1000，也不将日期数组取首项。对于文本、选项等其他字段，即使字符串内容看起来像时间戳也不转换为日期。

日期条件仍只使用第 4.1 节的字段。运行时日期配置由编译器生成，不添加到 DSL。

### 4.3 Branch Conditions

分支条件（`BranchCondition`）的结构与节点模板集中在 7.4。所有规则的 `left` 必须是 ref 对象；ref 的值类型由上游输出决定。

左侧引用标量日期时，按 4.2 选择日期操作符；例如日期等于使用 `DATE_EQ`，右值使用数字毫秒时间戳或标量日期 ref。

左侧引用数字数组时，使用 `ANY_OF` / `NONE_OF` 判断是否包含一个标量数字，或使用 `EXIST` / `UN_EXIST` 判断是否为空。例如，已确认 `$.http.amounts` 的输出 Schema 为 `array<number>` 时，包含数字 10 的条件为 `{"left":{"ref":"$.http.amounts"},"op":"ANY_OF","right":10}`。数组引用保留整个数组，不取首项；`right` 不能引用数字数组，也不能写为 `[10]`。

日期数组（例如 `$.find.records[*].due_at`）支持 `ANY_OF` / `NONE_OF` 与一个标量日期右值比较，以及 `EXIST` / `UN_EXIST`；不能使用标量日期操作符。Loop 当前项的日期 ref 仍保留来源表和字段信息。同一日期 ref 的类型由来源元数据决定，条件顺序不改变类型。

## 5. Topology

### 5.1 General Rules

- 流程必须包含且只包含一个 trigger。
- `trigger` 和 `Loop.loopEntry` 必须是存在的 step id；`next`、`branches[].to` 的字符串值也必须指向已有 step。
- 整个图必须无环，包括不可达节点形成的环。
- 普通终止节点生成时统一写 `next: null`，服务端也接受省略。`branches[].to` 省略或为 `null` 时均表示该分支无内部动作。
- 下游 FlowSchema 是单父树。分支执行后的公共动作写在 `ConditionBranch.next`；各分支内部末端写 `next: null`，由容器继续公共后继。不要让多个分支或分支内部节点显式连接同一个 step，也不要把公共 `next` 重复填入 `branches[].to`；多入边返回 `unsupported_branch_reconvergence`。
- 每个 step 都必须从 trigger 可达；不可达节点返回 `unreachable_step`。
- 分支与循环容器总嵌套最多 5 层，其中循环最多 2 层。最外层容器计第 1 层；进入分支体或循环体增加嵌套，公共 `next` 保持当前外层。普通串行节点和 `and/or` 表达式不计入容器层数。

### 5.2 ConditionBranch

`next` 指向分支执行后的公共后继，无公共后继时为 `null`。`branches[].to` 指向各分支的入口；无分支内部动作时省略或填 `null`，此时仍继续公共 `next`。至少一个分支的 `to` 必须指向已有 step。分支数量、id、条件映射和示例见 7.4。

### 5.3 Loop

- `loopEntry` 是必填非空字符串，并指向循环体入口。
- `next` 指向循环结束后的后续节点。
- 循环体末尾使用 `next: null`；不能指回 Loop、触发器或其他祖先节点。
- 运行时根据 Loop 节点重复执行循环体，DSL 不添加手工回边。

## 6. Trigger Nodes

| 节点 | 用途 | 必填字段 | 可选字段与默认值 | 类型和枚举 |
| --- | --- | --- | --- | --- |
| `WhenRecordCreated` | 创建记录时触发 | `sheetId`, `mustHaveFields` | `where`；无默认条件 | `mustHaveFields: fieldId`, `where: Condition` |
| `WhenRecordUpdated` | 指定字段更新时触发 | `sheetId`, `updatedFields` | `where`；无默认条件 | `updatedFields: fieldId[]`，非空 |
| `WhenRecordMatchCondition` | 记录新增或修改后满足条件时触发；同一记录可重复触发 | `sheetId`, `where` | 无 | `where: Condition` |
| `WhenRecordTimesUp` | 日期字段到期前后触发 | `sheetId`, `timeFieldId`, `timer` | `fieldType`, `where` | `period: minute/hour/day/week/month`; `timeType: record/config` |
| `WhenButtonClicked` | 表格按钮点击时触发 | `sheetId`, `buttonFieldId` | `where` | `buttonFieldId: fieldId` |
| `WhenFormSubmitted` | 表单视图提交时触发 | `sheetId`, `formViewId` | `where` | `formViewId: string` |
| `Scheduled` | 单次或周期时间触发 | `mode`, `timezone` 及对应模式字段 | 无 DSL 运行时默认字段 | `mode: once/daily/weekly/monthly/interval/cron` |

### 6.1 WhenRecordCreated

参数：

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `data.sheetId` | string | 是 | 触发表的真实 sheetId。 |
| `data.mustHaveFields` | string（fieldId） | 是 | 新记录需要填写的一个字段 ID。 |
| `data.where` | Condition | 否 | 记录筛选条件，结构见 4.1。 |

`mustHaveFields` 虽为复数命名，DSL 值仍是单个 fieldId，指定新记录需要填写的非空字段。编辑器定义的等待窗口为记录新建后最长 24 小时，在窗口内首次填写该字段时触发；不要把它当成字段数组或要求表内所有字段都非空。

输出值（以下以 step id `start` 为例）：

| 字段 | 类型 | 含义与引用 |
| --- | --- | --- |
| `rowId` | string | 触发记录 ID：`$.start.rowId`。 |
| `rowUrl` | string；启用链接展开时为 object | 记录链接：`$.start.rowUrl`；展开后的属性以实际输出 Schema 为准。 |
| `rowCreator` | string | 记录创建人：`$.start.rowCreator`。 |
| `rowCreateTime` | string | 创建时间，格式 `yyyy-MM-dd HH:mm`：`$.start.rowCreateTime`。 |
| `rowUpdater` | string | 记录更新人：`$.start.rowUpdater`。 |
| `rowUpdateTime` | string | 最后更新时间，格式 `yyyy-MM-dd HH:mm`：`$.start.rowUpdateTime`。 |
| `FIELD_ID` | 字段输出 Schema 指定的类型 | 触发记录中实际声明的表字段：`$.start.FIELD_ID`，不按字段显示名猜测。 |

节点形状示例：

```json
{
  "type": "WhenRecordCreated",
  "next": "send",
  "data": { "sheetId": "sheet_1", "mustHaveFields": "title" }
}
```

### 6.2 WhenRecordUpdated

参数：

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `data.sheetId` | string | 是 | 触发表的真实 sheetId。 |
| `data.updatedFields` | string[]（fieldId 数组） | 是 | 非空，关注其中任一字段的变更。 |
| `data.where` | Condition | 否 | 更新后还需满足的筛选条件，结构见 4.1。 |

`updatedFields` 必须是非空数组，表示关注其中任一字段的变更，不要求全部字段同时变化；填写 `where` 时还需满足该筛选条件。

输出值（以下以 step id `start` 为例）：

| 字段 | 类型 | 含义与引用 |
| --- | --- | --- |
| `rowId` | string | 更新的记录 ID：`$.start.rowId`。 |
| `rowUrl` | string；启用链接展开时为 object | 记录链接：`$.start.rowUrl`；展开后的属性以实际输出 Schema 为准。 |
| `rowCreator` | string | 记录创建人：`$.start.rowCreator`。 |
| `rowCreateTime` | string | 创建时间，格式 `yyyy-MM-dd HH:mm`：`$.start.rowCreateTime`。 |
| `rowUpdater` | string | 记录更新人：`$.start.rowUpdater`。 |
| `rowUpdateTime` | string | 最后更新时间，格式 `yyyy-MM-dd HH:mm`：`$.start.rowUpdateTime`。 |
| `FIELD_ID` | 字段输出 Schema 指定的类型 | 触发记录中实际声明的表字段：`$.start.FIELD_ID`，不限定为 `updatedFields`。 |

节点形状示例：
```json
{
  "type": "WhenRecordUpdated",
  "next": "update",
  "data": { "sheetId": "sheet_1", "updatedFields": ["status"] }
}
```

### 6.3 WhenRecordMatchCondition

参数：

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `data.sheetId` | string | 是 | 触发表的真实 sheetId。 |
| `data.where` | Condition | 是 | 记录满足的条件，结构见 4.1。 |

此触发器不保证每条记录只执行一次，也不要求记录从“不满足条件”变为“满足条件”。条件相关字段再次变化且记录仍满足 `where` 时，也可能再次触发。例如，条件为金额大于 0，金额从 1 改成 2 后仍可能触发。业务要求“仅首次满足时执行”或“每条记录只通知一次”时，必须先取得已确认的去重规则；不能仅靠此触发器声称已经实现，也不能自行添加状态字段。

输出值（以下以 step id `start` 为例）：

| 字段 | 类型 | 含义与引用 |
| --- | --- | --- |
| `rowId` | string | 本次满足条件并触发流程的记录 ID：`$.start.rowId`。 |
| `rowUrl` | string；启用链接展开时为 object | 记录链接：`$.start.rowUrl`；展开后的属性以实际输出 Schema 为准。 |
| `rowCreator` | string | 记录创建人：`$.start.rowCreator`。 |
| `rowCreateTime` | string | 创建时间，格式 `yyyy-MM-dd HH:mm`：`$.start.rowCreateTime`。 |
| `rowUpdater` | string | 记录更新人：`$.start.rowUpdater`。 |
| `rowUpdateTime` | string | 最后更新时间，格式 `yyyy-MM-dd HH:mm`：`$.start.rowUpdateTime`。 |
| `FIELD_ID` | 字段输出 Schema 指定的类型 | 满足条件的记录中实际声明的表字段：`$.start.FIELD_ID`。 |

节点形状示例：
```json
{
  "type": "WhenRecordMatchCondition",
  "next": "send",
  "data": {
    "sheetId": "sheet_1",
    "where": { "left": "status", "op": "EQ", "right": "done" }
  }
}
```

### 6.4 WhenRecordTimesUp

参数：

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `data.sheetId` | string | 是 | 触发表的真实 sheetId。 |
| `data.timeFieldId` | string（fieldId） | 是 | 到期日期字段的真实 ID。 |
| `data.fieldType` | string | 否 | 可由字段元数据补齐；填写时须与真实字段类型一致。 |
| `data.timer` | object | 是 | 到期时间配置。 |
| `data.timer.period` | `minute` / `hour` / `day` / `week` / `month` | 是 | 偏移单位。 |
| `data.timer.offset` | 整数（兼容整数数字字符串） | 是 | 相对字段时间的偏移量；0 表示当天或原时间。 |
| `data.timer.timeType` | `record` / `config` | 是 | 分别使用字段内时间或配置的时分。 |
| `data.timer.time` | object | 是 | 时分对象。 |
| `data.timer.time.hour` | 整数（兼容整数数字字符串） | 是 | 0–23。 |
| `data.timer.time.minute` | 整数（兼容整数数字字符串） | 是 | 0–59。 |
| `data.where` | Condition | 否 | 到期记录的筛选条件，结构见 4.1。 |
`timeFieldId` 使用真实字段 ID；服务端从当前字段元数据取 `latestId` 写入原生触发器，`fieldType` 可省略并由元数据补齐，填写时必须一致。支持有日期格式的 `date`、`createdTime` 和日期结果的 `formula` / `filter-up`；不支持 `updatedTime` 或包含 `NOW` 的计算字段。

`offset`、`hour`、`minute` 必须是整数，整数数字字符串会自动归一化；hour 范围为 0–23，minute 为 0–59。带时分格式的字段使用 `timeType: "record"`；纯日期格式使用 `"config"`，且 period 只能是 day/week/month。`createdTime` 的 offset 必须大于 0。服务端校验这些组合，不自动调整触发时刻。

`offset < 0` 表示相对字段时间提前，`offset > 0` 表示推后，单位由 `period` 指定。`offset: 0` 在 record 模式表示到达字段中的时间，在 config 模式表示字段日期当天的 `time.hour:time.minute`；例如纯日期字段的 `period: "day", offset: -1, time: {hour: 9, minute: 30}` 表示前一天 09:30。

输出值（以下以 step id `start` 为例）：

| 字段 | 类型 | 含义与引用 |
| --- | --- | --- |
| `rowId` | string | 到期记录 ID：`$.start.rowId`。 |
| `rowUrl` | string；启用链接展开时为 object | 记录链接：`$.start.rowUrl`；展开后的属性以实际输出 Schema 为准。 |
| `rowCreator` | string | 记录创建人：`$.start.rowCreator`。 |
| `rowCreateTime` | string | 创建时间，格式 `yyyy-MM-dd HH:mm`：`$.start.rowCreateTime`。 |
| `rowUpdater` | string | 记录更新人：`$.start.rowUpdater`。 |
| `rowUpdateTime` | string | 最后更新时间，格式 `yyyy-MM-dd HH:mm`：`$.start.rowUpdateTime`。 |
| `FIELD_ID` | 字段输出 Schema 指定的类型 | 到期记录中本触发场景允许输出的表字段：`$.start.FIELD_ID`。 |

以下假设 `due_at` 已确认是纯日期格式的可写日期字段：
```json
{
  "type": "WhenRecordTimesUp",
  "next": "send",
  "data": {
    "sheetId": "sheet_1",
    "timeFieldId": "due_at",
    "timer": {
      "period": "day",
      "offset": 0,
      "timeType": "config",
      "time": { "hour": 9, "minute": 30 }
    }
  }
}
```

### 6.5 WhenButtonClicked

参数：

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `data.sheetId` | string | 是 | 按钮所在表的真实 sheetId。 |
| `data.buttonFieldId` | string（fieldId） | 是 | 按钮字段的真实 ID。 |
| `data.where` | Condition | 否 | 被点击记录的筛选条件，结构见 4.1。 |

编辑器侧会校验按钮字段的绑定唯一性：同一按钮字段不能同时绑定多个流程，新流程应选择未被占用的按钮字段。

输出值（以下以 step id `start` 为例）：

| 字段 | 类型 | 含义与引用 |
| --- | --- | --- |
| `rowId` | string | 被点击按钮所在记录的 ID：`$.start.rowId`。 |
| `rowUrl` | string；启用链接展开时为 object | 记录链接：`$.start.rowUrl`；展开后的属性以实际输出 Schema 为准。 |
| `rowCreator` | string | 记录创建人：`$.start.rowCreator`。 |
| `rowCreateTime` | string | 创建时间，格式 `yyyy-MM-dd HH:mm`：`$.start.rowCreateTime`。 |
| `rowUpdater` | string | 记录更新人：`$.start.rowUpdater`。 |
| `rowUpdateTime` | string | 最后更新时间，格式 `yyyy-MM-dd HH:mm`：`$.start.rowUpdateTime`。 |
| `FIELD_ID` | 字段输出 Schema 指定的类型 | 按按钮触发场景可见的表字段：`$.start.FIELD_ID`。 |
| `executeUser` | string | 按钮点击者：`$.start.executeUser`；具体用户标识形式取决于宿主配置。 |

节点形状示例：
```json
{
  "type": "WhenButtonClicked",
  "next": "send",
  "data": { "sheetId": "sheet_1", "buttonFieldId": "approve_button" }
}
```

### 6.6 WhenFormSubmitted

参数：

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `data.sheetId` | string | 是 | 表单对应表的真实 sheetId。 |
| `data.formViewId` | string（viewId） | 是 | 表单视图的真实 ID。 |
| `data.where` | Condition | 否 | 提交记录的筛选条件，结构见 4.1。 |

输出值（以下以 step id `start` 为例）：

| 字段 | 类型 | 含义与引用 |
| --- | --- | --- |
| `rowId` | string | 表单提交生成的记录 ID：`$.start.rowId`。 |
| `rowUrl` | string；启用链接展开时为 object | 记录链接：`$.start.rowUrl`；展开后的属性以实际输出 Schema 为准。 |
| `rowCreator` | string | 记录创建人：`$.start.rowCreator`。 |
| `rowCreateTime` | string | 创建时间，格式 `yyyy-MM-dd HH:mm`：`$.start.rowCreateTime`。 |
| `rowUpdater` | string | 记录更新人：`$.start.rowUpdater`。 |
| `rowUpdateTime` | string | 最后更新时间，格式 `yyyy-MM-dd HH:mm`：`$.start.rowUpdateTime`。 |
| `FIELD_ID` | 字段输出 Schema 指定的类型 | 提交记录中实际声明的表字段：`$.start.FIELD_ID`。 |

节点形状示例：
```json
{
  "type": "WhenFormSubmitted",
  "next": "create",
  "data": { "sheetId": "sheet_1", "formViewId": "view_form_1" }
}
```

### 6.7 Scheduled

参数：每次只填写所选 `mode` 对应的模式字段。

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `data.mode` | `once` / `daily` / `weekly` / `monthly` / `interval` / `cron` | 是 | 定时模式。 |
| `data.timezone` | string | 是 | 显式指定时区；不自动使用运行环境时区。 |
| `data.at` | string | `once` 时是 | 单次执行时刻，格式 `yyyy-MM-dd HH:mm:ss`。 |
| `data.time` | string | `daily` / `weekly` / `monthly` 时是 | 每次执行的 24 小时制时刻，格式 `HH:mm`。 |
| `data.weekdays` | 非空的整数或单字符数字字符串数组 | `weekly` 时是 | 1–7，1 为周一、7 为周日。 |
| `data.days` | 1–31 的整数/标准十进制字符串数组，或 `last_day` / `first_workday` / `last_workday` | `monthly` 时是 | 指定每月日期或特殊工作日；数字数组非空。 |
| `data.every` | 正安全整数或标准十进制字符串 | `interval` 时是 | 间隔数值；单位为 `minute` 时至少 10。 |
| `data.unit` | `minute` / `hour` / `day` / `week` / `month` | `interval` 时是 | 间隔单位。 |
| `data.startAt` | string | `interval` 时是 | 周期开始时刻，格式 `yyyy-MM-dd HH:mm:ss`。 |
| `data.expression` | string | `cron` 时是 | 六段或七段 Quartz cron 表达式。 |

格式约束：

- `time` 必须是 24 小时制 `HH:mm`，例如 `09:00`。
- `at` 和 `startAt` 必须是 `yyyy-MM-dd HH:mm:ss`，例如 `2026-08-28 09:00:00`；不要使用 ISO 8601 字符串或对象。
- `weekdays` 必须是非空数组，推荐使用 1 到 7 的整数；兼容对应的单字符数字字符串 `"1"`～`"7"`，允许与整数混用。1 表示周一，7 表示周日。`"01"`、`"1.0"`、带空白的字符串、星期名称和越界值均不接受。
- 数字型 `days` 必须是由 1 到 31 的整数组成的非空数组，兼容对应的标准十进制字符串，可混用，例如 `[1, "15", 31]`；构建后 `daysOfMonth` 统一为字符串数组。
- `every` 必须是正安全整数，兼容对应的标准十进制字符串；构建后的 `interval` 为数字。`unit: "minute"` 时必须大于等于 10。
- 上述整数字符串不接受前导零、小数写法、指数写法、正负号或空白，例如 `"01"`、`"1.0"`、`"1e1"`、`" 10"`。生成端优先使用数字。
- `expression` 使用六段 Quartz cron（秒、分、时、日、月、周），可追加年份（1970–2099）；日与周其中一项必须使用 `?`。本地校验支持数字、列表、升序区间、`*`、`?` 和步进（如 `*/10`、`0/10`、`0-50/10`）。Quartz 星期编号是 1 表示周日、2 表示周一、7 表示周六，与 weekly 模式不同。
- cron 任意相邻触发时间至少间隔 10 分钟，包括跨小时和连续日期的跨午夜间隔；例如每小时 `*/17` 在 51 分到下一小时 0 分只间隔 9 分钟，不符合要求。
- 不接受五段 Linux cron。调用方应直接提供符合以上规则的 Quartz 表达式，服务端不自动转换。
- 与 `ScheduleSelectFormV3` 对齐：表单支持可选年份，提示最小间隔 10 分钟，cron 输入项只校验必填，预览通过 `computeScheduleTriggerTime` 计算。上述数字语法子集是 DSL 的本地校验范围，不是表单对全部 Quartz 语法的限制。
- Scheduled 的 `time` 始终是字符串；不要复用 `WhenRecordTimesUp.timer.time` 的 `{ hour, minute }` 对象结构。
- 所有周期模式均由编译器补齐 `endWay: "never"`、`skipNonWorkingDay: false` 等默认值，DSL 不传这些运行时字段。
- `timezone` 必须显式填写。SDK 定时表单当前提供的选项为 `GMT+08:00`（北京），本地 DSL 校验只检查其为非空字符串，不能由此推断任意 IANA 名称或偏移都受执行器支持。按北京时间调度时使用 `GMT+08:00`；其他时区需要调用方提供受支持的值。它与日期字段赋值的时区配置是不同位置的协议。

输出值：

| 字段 | 类型 | 含义与引用 |
| --- | --- | --- |
| 当前 DSL 未声明稳定的业务输出字段 | — | 定时触发器不提供表记录的 `rowId`、`rowUrl` 或字段值；不要据此构造 `$.start.FIELD_ID`。如宿主模板另声明输出，应以构建得到的实际 `outputSchema` 为准。 |

节点形状示例：
```json
{
  "type": "Scheduled",
  "next": "send",
  "data": {
    "mode": "weekly",
    "weekdays": [1, 3, 5],
    "time": "09:00",
    "timezone": "GMT+08:00"
  }
}
```

## 7. Action Nodes

| 节点 | 用途 | 必填字段 | 可选字段与默认值 | 类型和枚举 |
| --- | --- | --- | --- | --- |
| `FindRecords` | 查询表记录 | `sheetId`, `where`, `outputFields` | `terminateIfNotFound` | `where: Condition`; `outputFields: fieldId[]`，非空 |
| `CreateRecord` | 新增记录 | `sheetId`, `values` | 无 | `values: Record<fieldId, FieldValue>`，非空 |
| `UpdateRecord` | 更新记录 | `sheetId`, `target`, `values` | 无 | `target.type: all/previous/match` |
| `ConditionBranch` | 条件路由 | `branches`, `data.conditions` | `next` 为公共后继，无则填 `null` | 共 2–8 个分支，含一个位置不限的 default；完整格式见 7.4 |
| `Loop` | 遍历数组、文本或范围 | `loopEntry`, `data.mode` 及模式字段 | `next`; `maxRuns` 默认 100；`allowDuplicate` 默认 false | `mode: array/split_text/range` |
| `SendMessage` | 向用户或群发消息 | `title`, `to` | `sender`, `content`, `buttons`, `exclusiveClick` 默认 false；按钮颜色默认 blue | 接收人类型见 3.4；按钮最多 3 个 |
| `CreateGroup` | 创建内部群聊 | `title`, `ownerUserId`, `memberUserIds` | `managerUserIds`, `settings`；settings 默认值见本节 | 原生 staffId 参数使用 `{userId, corpId}` 或 ref |
| `HttpRequest` | 发起 HTTP 请求 | `url` | `method` 默认 GET；`response` 默认 text；`timeout` 默认 10；另有 query/headers/body/apiSecret | method 和 body/response 枚举见本节 |
| `Python` | 执行 Python | `code` | `params`; `output` 默认 text | 参数和输出枚举见本节 |

### 7.1 FindRecords

参数：

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `data.sheetId` | string | 是 | 查询表的真实 sheetId。 |
| `data.where` | Condition | 是 | 记录筛选条件，结构见 4.1。 |
| `data.outputFields` | string[]（fieldId，另可选 `rowId` / `rowUrl`） | 是 | 非空；包含后续要引用的输出字段。 |
| `data.terminateIfNotFound` | boolean | 否 | 无匹配记录时是否终止流程；生成时应按业务意图显式填写。 |

`outputFields` 必须非空，且应包含后续引用的记录字段。查找结果数 `recordCount` 是节点级输出，不加入 `outputFields`；仅需数量时仍须选择至少一个输出字段，例如 `rowId`。`where` 中的日期字段按第 4.2 节使用日期操作符和时间戳右值。

`terminateIfNotFound` 控制没有匹配记录时是否继续流程：`true` 表示终止流程，`false` 表示继续执行后续节点。编辑器在缺省时显示“继续执行”，DSL 编译器按原值透传该字段；生成时显式写出符合业务要求的布尔值，不依赖未知的服务端缺省行为。

输出值（以下以 step id `find` 为例）：

| 字段 | 类型 | 含义与引用 |
| --- | --- | --- |
| `recordCount` | number | 查找结果数，与 `records` 同级：`$.find.recordCount`。仅在最终输出 Schema 声明该字段时可用，不受 `outputFields` 选择影响。 |
| `records` | array<object> | 匹配记录数组：`$.find.records[*]` 表示每条记录。无匹配结果时仍是该数组结构；是否继续取决于 `terminateIfNotFound`。 |
| `records[*].rowId` | string | 仅在 `outputFields` 选择 `rowId` 时声明：`$.find.records[*].rowId`。 |
| `records[*].rowUrl` | string；启用链接展开时为 object | 仅在 `outputFields` 选择 `rowUrl` 时声明：`$.find.records[*].rowUrl`；展开属性以实际输出 Schema 为准。 |
| `records[*].FIELD_ID` | 字段输出 Schema 指定的类型 | 仅能引用 `outputFields` 中已选且在最终 Schema 声明的表字段：`$.find.records[*].FIELD_ID`。 |

数量判断可用 `{"left":{"ref":"$.find.recordCount"},"op":"GT","right":0}`；该引用也可直接写入数字字段或用于消息文本混排，不加 `[*]` 或 `.number`。需要处理无匹配记录的后续分支时显式设置 `terminateIfNotFound: false`。未声明该输出时不能使用，也不能用 `records.length` 替代；数量统计口径及记录返回上限以运行时约定为准。

节点形状示例：
```json
{
  "type": "FindRecords",
  "next": "loop",
  "data": {
    "sheetId": "sheet_1",
    "where": { "left": "status", "op": "EQ", "right": "open" },
    "outputFields": ["rowId", "title", "owner"],
    "terminateIfNotFound": false
  }
}
```

### 7.2 CreateRecord

参数：

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `data.sheetId` | string | 是 | 新增记录的目标表 sheetId。 |
| `data.values` | Record<fieldId, FieldValue> | 是 | 非空字段赋值对象；key 为真实 fieldId，值结构见 3.3。 |

`values` 的 key 是 fieldId，且必须非空。

输出值（以下以 step id `create` 为例）：

| 字段 | 类型 | 含义与引用 |
| --- | --- | --- |
| `rowId` | string | 新记录 ID：`$.create.rowId`。 |
| `rowUrl` | string；启用链接展开时为 object | 新记录链接：`$.create.rowUrl`；展开属性以实际输出 Schema 为准。 |
| `FIELD_ID` | 字段输出 Schema 指定的类型 | 创建结果的表字段：`$.create.FIELD_ID`；实际范围由宿主动态输出 Schema 决定，不保证等于 `values` 的全部 key。 |

节点形状示例：
```json
{
  "type": "CreateRecord",
  "next": null,
  "data": {
    "sheetId": "sheet_1",
    "values": {
      "title": { "ref": "$.start.title" },
      "status": { "option": "待处理" }
    }
  }
}
```

### 7.3 UpdateRecord

参数：

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `data.sheetId` | string | 是 | 更新记录的目标表 sheetId。 |
| `data.target` | object | 是 | 只能使用下面三种目标结构之一。 |
| `data.target.type` | `all` / `previous` / `match` | 是 | 决定更新范围和其他必填字段。 |
| `data.target.step` | string（step id） | `previous` 时是 | 已确认的上游记录来源 step。 |
| `data.target.rowId` | string 或 RefValue | `previous` 时是 | 被更新的真实记录 ID 或上游记录 ID 引用。 |
| `data.target.where` | Condition | `match` 时是 | 对目标表记录的筛选条件，结构见 4.1。 |
| `data.values` | Record<fieldId, FieldValue> | 是 | 非空字段赋值对象；key 为目标表可写字段的真实 ID。 |

`target.type` 只允许 `all`、`previous`、`match`。不要使用 `current`、`record` 或自定义名称。

`all` 选择 `data.sheetId` 对应表中的所有记录，不是“上一查询返回的所有记录”；`match` 选择该表中满足 `target.where` 的记录；`previous` 使用已确认的上游记录来源，`step` 填 DSL step id，`rowId` 填真实记录 ID 或可用的上游 ref。`step` 不填写编辑器显示的第几步或运行时 nodeId，记录来源必须与目标表一致。

输出值（以下以 step id `update` 为例；必须先按 `target.type` 选路径）：

| `target.type` | 字段 | 类型 | 含义与引用 |
| --- | --- | --- | --- |
| `previous` | `rowId` | string | 上游被更新记录的 ID：`$.update.rowId`。 |
| `previous` | `FIELD_ID` | 字段输出 Schema 指定的类型 | 更新后实际声明的记录字段：`$.update.FIELD_ID`；范围可能受宿主功能开关影响。此模式没有 `rowUrl`。 |
| `all` / `match` | `records` | array<object> | 更新结果数组：`$.update.records[*]` 表示每条记录。 |
| `all` / `match` | `records[*].FIELD_ID` | 字段输出 Schema 指定的类型 | 本次选定的更新字段：`$.update.records[*].FIELD_ID`；不推断 `rowId`、`rowUrl` 或未更新字段存在。 |

节点形状示例（更新上游记录）：

```json
{
  "type": "UpdateRecord",
  "next": null,
  "data": {
    "sheetId": "sheet_1",
    "target": {
      "type": "previous",
      "step": "start",
      "rowId": { "ref": "$.start.rowId" }
    },
    "values": { "status": { "option": "已处理" } }
  }
}
```

按日期和状态匹配记录时，将条件写在 `data.target.where`，写入值放在 `data.values`。以下假设 `due_at` 是日期字段 ID，`status` 是单选字段 ID；其 ID 和选项值均须替换为真实上下文中的值：

```json
{
  "type": "UpdateRecord",
  "next": null,
  "data": {
    "sheetId": "sheet_1",
    "target": {
      "type": "match",
      "where": {
        "and": [
          { "left": "due_at", "op": "DATE_EQ", "right": 1788710400000 },
          { "left": "status", "op": "EQ", "right": { "option": "待处理" } }
        ]
      }
    },
    "values": { "status": { "option": "已处理" } }
  }
}
```

`record.condition` 和 `fields` 是运行时配置字段，不是此处的 DSL 字段；日期筛选右值与 `values` 中的日期字段赋值分别遵循第 4.2 节和第 3.3 节。

### 7.4 ConditionBranch

生成顺序：先确定公共后继 `next`、各分支的 `id` 和内部动作入口；再按非默认分支 id 填写 `data.conditions`。`id` 标识本节点内的分支；`to` 指定分支内部的入口，无内部动作时省略或填 `null`。

参数（包含本节点专有的 Step 字段）：

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `type` | `ConditionBranch` | 是 | 节点类型。 |
| `next` | 字符串或 `null` | 是（生成格式） | 公共后继 step id；没有公共后继时填 `null`。 |
| `branches` | 数组，2–8 项 | 是 | 至少一个普通分支和恰好一个 `default`。 |
| `branches[].id` | 非空字符串 | 是 | 节点内唯一；`default` 位置不限。 |
| `branches[].to` | 字符串或 `null` | 否 | 分支内部入口；省略或填 `null` 表示无内部动作，但所有分支中至少一个必须指向已有 step。 |
| `data` | object | 是 | 包含 `conditions`。 |
| `data.conditions` | Record<分支 id, BranchCondition> | 是 | key 与所有非默认分支 id 一一对应，不写 `default`。 |
| `data.conditions[普通分支 id]` | BranchCondition | 对每个普通分支都是 | 该分支的条件，可使用规则或 `and` / `or` 组合。 |

至少一个分支的 `to` 必须指向已有 step，该分支也可以是 `default`。所有分支都省略 `to` 或填 `null`（含两者混用）非法，即使本节点有公共 `next`；没有分支内部动作时移除条件节点并保留所需公共后继。分支内部末端填 `next: null`，不再显式连接公共后继。业务动作信息不足时先补齐信息。

分支条件由运行时判断；构建 schema 时不检查各分支条件是否互斥。多个普通分支可能同时满足、且业务结果取决于执行顺序时，必须取得调用方已确认的选择规则，或按明确业务要求改写为互斥条件；否则停止提交。不能仅从 `branches` 的排列顺序推断。

分支条件的嵌套参数：每个对象只能选择规则、`and` 或 `or` 其中一种形状，规则适用于任意嵌套层。

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| 规则的 `left` | RefValue | 规则中是 | 只含 `ref`，引用上游输出或系统变量。 |
| 规则的 `op` | ConditionSymbol | 规则中是 | 操作符及类型约束见 4.2。 |
| 规则的 `right` | FieldValue | 除 `EXIST` / `UN_EXIST` 外是 | 两个存在性操作符生成时省略 `right`。 |
| 组合的 `and` | BranchCondition[] | 使用全部满足组合时是 | 对象只含 `and`，数组非空。 |
| 组合的 `or` | BranchCondition[] | 使用任一满足组合时是 | 对象只含 `or`，数组非空。 |

从已确认的左侧类型选择操作符和匹配的右值，枚举见 4.2；标量日期等于使用 `DATE_EQ`。每个目标 step 都必须存在且从 trigger 可达；连接不能形成环，公共动作按 `next` 规则填写。

输出值（以下以 step id `branch` 为例）：

| 字段 | 类型 | 含义与引用 |
| --- | --- | --- |
| `execNodeName` | string | 本次执行的分支名称：`$.branch.execNodeName`。 |
| `execNodeId` | string | 本次执行的运行时分支节点 ID：`$.branch.execNodeId`；它不是 DSL 的 `branches[].id` 或目标 step id。 |

此节点不创建新表记录；在公共后继中仍可按拓扑规则引用其上游。

节点形状示例（单个节点）：假设 `start` 在本节点上游，`amount` 是已确认的数值字段 ID。金额不小于 1000 时执行 `notify`，否则结束。

```json
{
  "type": "ConditionBranch",
  "next": null,
  "branches": [
    { "id": "high", "to": "notify" },
    { "id": "default", "to": null }
  ],
  "data": {
    "conditions": {
      "high": {
        "left": { "ref": "$.start.amount" },
        "op": "GTE",
        "right": 1000
      }
    }
  }
}
```

公共后继示例（单个节点）：金额不小于 1000 时先执行 `notify_high`，然后执行 `notify_all`；否则直接执行 `notify_all`。两个目标 step 都需定义，`notify_high` 的末端填 `next: null`。default 放在首项不改变其兜底含义；省略其 `to` 与填写 `to: null` 等价。

```json
{
  "type": "ConditionBranch",
  "next": "notify_all",
  "branches": [
    { "id": "default" },
    { "id": "high", "to": "notify_high" }
  ],
  "data": {
    "conditions": {
      "high": {
        "left": { "ref": "$.start.amount" },
        "op": "GTE",
        "right": 1000
      }
    }
  }
}
```

多分支示例（单个节点）：金额小于 1000 执行 `notify_small`；金额在 [1000, 5000) 或不小于 10000 时执行 `notify_range`；其余情况执行 `notify_default`。示例中的所有目标 step 都需要在完整流程中定义。

```json
{
  "type": "ConditionBranch",
  "next": null,
  "branches": [
    { "id": "small", "to": "notify_small" },
    { "id": "range", "to": "notify_range" },
    { "id": "default", "to": "notify_default" }
  ],
  "data": {
    "conditions": {
      "small": { "left": { "ref": "$.start.amount" }, "op": "LT", "right": 1000 },
      "range": {
        "and": [
          { "left": { "ref": "$.start.amount" }, "op": "GTE", "right": 1000 },
          {
            "or": [
              { "left": { "ref": "$.start.amount" }, "op": "LT", "right": 5000 },
              { "left": { "ref": "$.start.amount" }, "op": "GTE", "right": 10000 }
            ]
          }
        ]
      }
    }
  }
}
```

### 7.5 Loop

参数（含循环专有的 Step 字段）：

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `loopEntry` | string（step id） | 是 | 循环体入口，必须指向已有 step。 |
| `next` | string（step id）或 `null` | 否 | 循环结束后的后继，不是循环体入口。 |
| `data.mode` | `array` / `split_text` / `range` | 是 | 决定循环数据来源。 |
| `data.items` | RefValue 或由 Primitive/RefValue 组成的数组 | `array` 时是 | 按数组元素逐条循环。 |
| `data.text` | InterpolatedTextValue | `split_text` 时是 | 先拼接文字和变量，再拆分为循环项。 |
| `data.separator` | 非空 string | `split_text` 时是 | 固定分隔符，不接受 ref 或插值数组。 |
| `data.allowDuplicate` | boolean | 否，仅 `split_text` 可填 | 默认 `false`；编译器原样透传。 |
| `data.start` | 安全整数 | `range` 时是 | 数字范围起点，固定值。 |
| `data.end` | 安全整数 | `range` 时是 | 数字范围终点，固定值。 |
| `data.step` | 非零安全整数 | `range` 时是 | 递增值，固定值。 |
| `data.maxRuns` | 正安全整数 | 否 | 最大循环次数；默认 100。 |

循环体引用当前项时使用 `$.loop.item`。循环体末尾不能指回 Loop。

`array` 按数组元素逐条循环；`split_text` 先拼接 text 中的文字和变量，再用固定的 `separator` 拆分文本，逐条循环。`separator` 必须是非空字符串，允许一个空格；不接受 ref 或插值数组。`range` 的 `start`、`end`、`step` 分别对应起始值、结束值、递增值，必须是固定安全整数，`step` 不能为 0；`maxRuns` 必须是固定正安全整数，省略时为 100。这些整数位置不接受数字字符串或 ref。最大允许条数可由宿主的校验能力覆盖，不把 SDK 默认表单的 500 条上限当成所有环境的统一限制。

`allowDuplicate` 仅在 `split_text` 模式可填写，值为 boolean，省略时为 `false`。编译器将该布尔值原样传给运行时同名配置，不取反。字段名和 SDK 的“对循环内容进行去重”界面文案不能单独证明执行器的去重语义；业务依赖重复项处理时，必须取得调用方已确认的执行约定，否则停止提交，不能仅凭名称推断 true/false 的效果。

输出值（以下以 step id `loop` 为例；循环体内使用）：

| 字段 | 类型 | 含义与引用 |
| --- | --- | --- |
| `item` | 随模式及输入而定 | 本轮元素：`$.loop.item`；源数组元素是对象且输出 Schema 声明字段时可用 `$.loop.item.FIELD_ID`。 |
| `step` | number | SDK 声明的循环递增值：`$.loop.step`。 |
| `position` | number | SDK 声明的执行位置：`$.loop.position`。 |
| `index` | number | SDK 声明的当前循环序号：`$.loop.index`。 |
| `items` | array<与 `item` 同类型> | SDK 声明的全部循环数据：`$.loop.items`；不是循环体动作结果的聚合。 |

序号起点、range 是否包含 end、超过 maxRuns 时的执行器处理方式，不能仅从这些字段定义推断；业务依赖这些边界时必须取得调用方已确认的执行约定，否则停止提交。`Loop.next` 不能直接引用循环体内部动作的输出。

节点形状示例：
```json
{
  "type": "Loop",
  "loopEntry": "send_each",
  "next": "done",
  "data": {
    "mode": "array",
    "items": { "ref": "$.find.records[*]" },
    "maxRuns": 100
  }
}
```

### 7.6 SendMessage

参数：

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `data.title` | InterpolatedTextValue | 是 | 非空消息标题；可使用纯文本、ref 或文本混排。 |
| `data.sender` | object | 否 | 指定个人发送人；省略时由运行时选择机器人。 |
| `data.sender.type` | `person` | 填写 `sender` 时是 | 发送人类型；不在 DSL 中填写 uid。 |
| `data.to` | object | 是 | 接收人容器。 |
| `data.to.users` | ReceiverValue[] | 否，但两类接收人至少一类非空 | 用户项为 `{userId, corpId}` 或 ref。 |
| `data.to.conversations` | ConversationReceiverValue[] | 否，但两类接收人至少一类非空 | 群项为 `{group: cid}` 或 ref。 |
| `data.content` | TextValue、`null` 或 SoltTextValue | 否 | 消息正文；SoltText 富文本片段见 3.6。 |
| `data.buttons` | MessageButton[] | 否 | 消息卡片按钮，最多 3 个；每项字段见下表。 |
| `data.exclusiveClick` | boolean 或 `true` / `false` 字符串 | 否 | 默认 `false`；非 link 按钮的互斥一次性设置。 |

标题混排采用 SoltText 的纯文本 / 引用子集：`{ text: string | number | boolean }` 和严格的 `{ ref: string }`，也接受裸字符串、数字、布尔值。单对象标题和数组中的 ref 均不接受 `title` 或其他额外字段。最终标题不生成 ASL：数组混排拼接为一个字符串，单个数字或布尔值按原类型写入（生成端优先直接写字符串）；`mention`、`composite` 只能用于正文。

例如，以下 DSL 标题：

```json
[
  { "text": "测试" },
  { "ref": "$.start['01ZM8y7']" }
]
```

数组首项也可以直接写字符串 `"测试"`，表示固定文本与后续变量值拼接。字段值、条件、接收人、按钮链接、HTTP 和 Python 参数中的 ref 同样只允许 `ref` 字段。

接收人约束：

- `to.users`、`to.conversations` 必须是数组。
- 两个数组至少有一个非空。
- 用户项是 `{ userId, corpId }` 或 ref，不能直接写 userId 字符串。
- 群项是 `{ group: "cid" }` 或 ref，不能直接写 cid 字符串。

`data.buttons[]` 的参数：

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `id` | 非空 string | 否 | 按钮标识。 |
| `name` | 非空 string | 是 | 按钮名称，最多 20 个字符。 |
| `color` | `gray` / `inverse_blue` / `blue` / `red` / `gold` | 否 | 默认 `blue`。 |
| `onceClick` | boolean 或 `true` / `false` 字符串 | 否 | 默认 `false`；link 按钮不能为 `true`。 |
| `clickedButtonName` | 非空 string | 否 | 一次性按钮点击后的文案。 |
| `action` | object | 是 | 只能使用下面三种动作结构之一。 |
| `action.type` | `link` / `updateRecord` / `flow` | 是 | 决定该动作的其他必填字段。 |
| `action.url` | InterpolatedStringValue | `link` 时是 | 打开链接的 URL；可使用非空字符串、ref 或文本混排。混排不能全部为空文本，例如 `[""]`、`[{"text":""}]` 非法。 |
| `action.values` | Record<fieldId, FieldValue> | `updateRecord` 时是 | 非空，只能填写触发记录中可写的字段。 |
| `action.flowId` | 非空 string | `flow` 时是 | 触发表可绑定的已启用按钮流程 ID。 |

按钮选择规则：

| 点击后的业务 | `action.type` | 支持的触发器 | 目标与约束 |
| --- | --- | --- | --- |
| 打开链接 | `link` | 所有触发器，包括 `Scheduled` | 不填写 `sheetId`、`values` 或 `flowId`。 |
| 更新触发记录 | `updateRecord` | 下列六种表记录触发器 | 运行时目标为触发表；values 的 key 是触发表可写字段的 fieldId。 |
| 执行按钮自动化 | `flow` | 下列六种表记录触发器 | 从触发表可绑定的已启用按钮触发自动化中选择；不填写 `sheetId`、`values` 或 `url`。 |

表记录触发器是 `WhenRecordCreated`、`WhenRecordUpdated`、`WhenRecordMatchCondition`、`WhenRecordTimesUp`、`WhenButtonClicked` 和 `WhenFormSubmitted`；触发表为 `steps[trigger].data.sheetId`，必须是非空的真实 sheetId。

- `updateRecord` 的目标固定为触发记录，不能填写 rowId 或 target 来改成前置查询、新增记录或 Loop 当前项；其 `values` 只能写入更新记录场景允许写入的字段，不能写同步、扩展、公式或其他只读字段。只读字段仍可在合法位置作为读取引用。
- `updateRecord.action.sheetId` 无需填写；若传入则忽略。构建时以触发表为准。
- `Scheduled` 不支持 `updateRecord` 和 `flow` 按钮。前置动作选表或额外给 Scheduled 添加 sheetId 都不能改变此限制。
- 当前 DSL 不支持 `createRecord` 卡片按钮；不要将独立的 `CreateRecord` 节点当成点击后执行的按钮动作。
- `buttons` 最多三个；每个按钮的 `name` 必须是非空字符串且不超过 20 个字符。`id` 和 `clickedButtonName` 若填写也必须非空，不使用时省略。
- `color` 默认 `blue`；`onceClick` 默认 `false`，`link` 不允许 `onceClick: true`。`clickedButtonName` 仅在一次性按钮上生效，省略时使用默认完成文案。
- `SendMessage.data.exclusiveClick` 默认 `false`；设为 `true` 会让所有非 link 按钮成为互斥的一次性按钮，即使某个按钮填写了 `onceClick: false`。link 按钮不参与互斥。
- `onceClick` 和 `exclusiveClick` 优先使用布尔值，兼容大小写不限的完整 `"true"` / `"false"` 字符串。校验与构建按对应布尔语义处理，最终节点参数为 `"true"` / `"false"`；不接受 `0`、`1`、带空白或额外引号的字符串。link 按钮同样不允许 `onceClick: "True"`。

输出值（以下以 step id `send` 为例）：

| 字段 | 类型 | 含义与引用 |
| --- | --- | --- |
| `success` | boolean | 消息动作是否执行成功：`$.send.success`；这是 SDK `SendMessage` 输出 Schema 明确声明的字段。 |

节点形状示例：
```json
{
  "type": "SendMessage",
  "next": null,
  "data": {
    "title": "任务提醒",
    "content": [
      { "text": "任务：" },
      { "ref": "$.start.title" }
    ],
    "to": {
      "users": [
        { "userId": "staff_1", "corpId": "ding_x" },
        { "ref": "$.system_node.ownerUserId" }
      ],
      "conversations": [
        { "group": "123456" }
      ]
    }
  }
}
```

按钮示例：以下每个 JSON 对象都是 `SendMessage.data.buttons` 数组中的一项，不是完整 workflow；资源 ID 和 URL 必须替换为真实值。

跳转按钮，适用于 `Scheduled` 或表记录触发器：

```json
{
  "name": "查看详情",
  "action": { "type": "link", "url": "https://example.com/task" }
}
```

更新按钮：假设触发表为 `SHEET_ID_REQUIRED`，`FIELD_ID_REQUIRED` 已确认为该表的可写文本字段：

```json
{
  "name": "标记完成",
  "onceClick": true,
  "clickedButtonName": "已完成",
  "action": {
    "type": "updateRecord",
    "values": { "FIELD_ID_REQUIRED": "已完成" }
  }
}
```

流程按钮：假设 `FLOW_ID_REQUIRED` 来自触发表的可绑定流程列表：

```json
{
  "name": "执行处理",
  "action": { "type": "flow", "flowId": "FLOW_ID_REQUIRED" }
}
```

### 7.7 CreateGroup

参数：

| 参数 | 类型 | 是否必填 | 说明与默认值 |
| --- | --- | --- | --- |
| `data.title` | InterpolatedTextValue | 是 | 非空群名，可使用文字与变量混排。 |
| `data.ownerUserId` | StaffReceiverValue | 是 | 群主；固定值填写 `{userId, corpId}`，也可使用 ref。 |
| `data.memberUserIds` | StaffReceiverValue[] | 是 | 非空群成员数组。 |
| `data.managerUserIds` | StaffReceiverValue[] | 否 | 群管理员数组；填写时必须非空。 |
| `data.settings` | object | 否 | 建群设置；省略或只填写部分字段时，其他字段使用下列默认值。 |
| `data.settings.showHistory` | boolean | 否 | 新成员可查看历史消息，默认 `true`。 |
| `data.settings.onlyOwnerAndManagersCanManage` | boolean | 否 | 仅群主和管理员可管理，默认 `false`。 |
| `data.settings.joinValidation` | boolean | 否 | 入群验证，默认 `true`。 |
| `data.settings.searchable` | boolean | 否 | 群可被搜索，默认 `true`。 |
| `data.settings.muteAll` | boolean | 否 | 全员禁言，默认 `false`。 |
| `data.settings.onlyOwnerCanAtAll` | boolean | 否 | 仅群主和群管理员可 @所有人，默认 `false`。 |

`memberUserIds` 必须非空；如果提供 `managerUserIds`，它也必须非空。所有 settings 值都是 boolean。

这些默认值与 SDK 的建群配置一致。

输出值（以下以 step id `create_group` 为例）：

| 字段 | 类型 | 含义与引用 |
| --- | --- | --- |
| `result` | string（仅宿主声明时） | 本地测试节点模板将其标为群组 ID：`$.create_group.result`；实际可用性以当前宿主节点的 `outputSchema` 为准。 |
| `group_link` | string（仅宿主声明时） | 本地测试节点模板将其标为入群链接：`$.create_group.group_link`；实际可用性以当前宿主节点的 `outputSchema` 为准。 |

本地 DSL 编译器不生成 CreateGroup 的固定输出 Schema；不要仅凭测试模板推断两个字段在所有环境中存在。

节点形状示例：
```json
{
  "type": "CreateGroup",
  "next": null,
  "data": {
    "title": "项目群",
    "ownerUserId": { "ref": "$.system_node.ownerUserId" },
    "memberUserIds": [
      { "userId": "staff_1", "corpId": "ding_x" }
    ],
    "settings": { "searchable": true, "joinValidation": true }
  }
}
```

### 7.8 HttpRequest

参数：

| 参数 | 类型 | 是否必填 | 说明与默认值 |
| --- | --- | --- | --- |
| `data.method` | `GET` / `POST` / `PATCH` / `DELETE` / `PUT` / `OPTIONS` | 否 | 默认 `GET`。 |
| `data.url` | InterpolatedTextValue | 是 | 非空 HTTP(S) URL；静态值须有有效 host，动态值可从 ref 开始。 |
| `data.query` | Record<string, InterpolatedTextValue> | 否 | 查询参数，各值可用文字与变量混排。 |
| `data.headers` | Record<string, InterpolatedTextValue> | 否 | 请求头，各值可用文字与变量混排。 |
| `data.body` | object | 否 | 请求体，按 `contentType` 选择一种结构。 |
| `data.body.contentType` | `application/json` / `application/x-www-form-urlencoded` | 填写 `body` 时是 | 决定使用 `value` 还是 `fields`。 |
| `data.body.value` | JSON object | JSON body 时是 | 顶层须为对象；内部可包含 Primitive、RefValue、数组和嵌套对象。 |
| `data.body.fields` | Record<string, InterpolatedTextValue> | 表单 body 时是 | 表单字段值可用文字与变量混排。 |
| `data.response` | object | 否 | 响应格式配置；省略时使用 text。 |
| `data.response.format` | `text` / `json` | 填写 `response` 时是 | 决定输出是文本根值还是 JSON 样本结构。 |
| `data.response.sample` | JSON object 或 array | `json` 响应时是 | 代表性返回结构，不包含 ref 或真实秘密。 |
| `data.timeout` | 1–180 的整数、标准十进制字符串或 RefValue | 否 | 超时秒数，默认 10；字符串会归一为数字。 |
| `data.apiSecret` | InterpolatedTextValue | 否 | 仅在用户明确提供认证信息时填写。 |

约束：

- method 默认 `GET`。
- 静态 URL 必须是带有效 host 的 `http` 或 `https` URL；动态 URL 可以 ref 开头。
- timeout 是 1 到 180 的整数或 ref，默认 10 秒；兼容对应标准十进制字符串（如 `"10"`），构建前转为数字。字符串不接受前导零、小数、指数、正负号和空白，范围约束不变。
- JSON body 顶层必须是对象，内部可以使用 JSON 值和 ref。精确的 `{ref}` 会转成运行时引用；`[{text: "前缀"}, {ref: "$.start.title"}]` 在这里仍是 JSON 数组，不会拼成字符串。需要计算 JSON 内的拼接字符串时，先通过 Python 等节点生成字符串再引用结果。
- JSON response sample 只描述返回结构，不能包含 ref 或真实秘密。
- 不把 token、密码或个人信息写进示例；只有用户明确提供时才使用 `apiSecret`。

输出值（以下以 step id `http` 为例）：

| `response.format` | 字段 | 类型 | 含义与引用 |
| --- | --- | --- | --- |
| `text`（默认） | 响应根值 | string | HTTP 响应正文；输出 Schema 是字符串，没有自动添加的 `result` 字段。 |
| `json` | 响应根值 | sample/schema 指定的 object 或 array | 输出直接对应 `response.sample` 的根结构，不包一层 `result`。 |
| `json` | `FIELD_PATH` | sample/schema 指定的类型 | sample 为 `{"id":"example"}` 时引用 `$.http.id`；sample 自身包含 `result.id` 时才引用 `$.http.result.id`。数组元素路径也必须在实际 Schema 中存在。 |

此表没有 HTTP 状态码等未声明字段；下游只引用本节点真实输出 Schema 中存在的路径。
节点形状示例：
```json
{
  "type": "HttpRequest",
  "next": "create",
  "data": {
    "method": "POST",
    "url": [
      { "text": "https://api.example.com/orders/" },
      { "ref": "$.start.order_id" }
    ],
    "headers": {
      "Content-Type": "application/json"
    },
    "body": {
      "contentType": "application/json",
      "value": {
        "orderId": { "ref": "$.start.order_id" }
      }
    },
    "response": {
      "format": "json",
      "sample": { "result": { "id": "example" } }
    },
    "timeout": 10
  }
}
```

### 7.9 Python

参数：

| 参数 | 类型 | 是否必填 | 说明与默认值 |
| --- | --- | --- | --- |
| `data.code` | 非空 string | 是 | 定义 `def main(params: dict)` 的 Python 代码。 |
| `data.params` | PythonParameter[] | 否 | 传给 `main` 的参数列表，按声明顺序映射。 |
| `data.params[].name` | 非空 string | 每个参数中是 | 区分大小写，列表内不能重复。 |
| `data.params[].type` | `string` / `number` / `boolean` / `date-time` / `userId` / `userIdList` / `conversationId` | 每个参数中是 | 决定 `value` 的合法结构，见下表。 |
| `data.params[].value` | 随 `type` 而定 | 每个参数中是 | 按下表填写，不能省略。 |
| `data.output` | object | 否 | 输出配置；省略时默认 `text`。 |
| `data.output.type` | `text` / `number` / `boolean` / `json` / `none` | 填写 `output` 时是 | 选择输出类型。 |
| `data.output.sample` | JSON object 或 array | 否；`json` 时与 `schema` 至少填一个 | 不含 ref 的代表性样本；两者都提供时以 `schema` 为准。 |
| `data.output.schema` | IModelSchema | 否；`json` 时与 `sample` 至少填一个 | 显式描述返回值结构，字段见下表。 |

`data.params[].value` 按参数类型填写：

| `params[].type` | `value` 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `string` | InterpolatedTextValue | 是 | 可使用文字与变量混排。 |
| `number` | number 或 RefValue | 是 | 数值或同类型的上游引用。 |
| `boolean` | boolean 或 RefValue | 是 | 布尔值或同类型的上游引用。 |
| `date-time` | 毫秒时间戳 number 或 RefValue | 是 | 运行时传给 `main` 的值是日期字符串。 |
| `userId` | StaffReceiverValue | 是 | 固定用户对象或用户 ref。 |
| `userIdList` | StaffReceiverValue[] 或 RefValue | 是 | 用户数组或返回人员数组的 ref。 |
| `conversationId` | ConversationReceiverValue[] 或 RefValue | 是 | 群数组或返回会话数组的 ref。 |

- `code` 必须非空并定义 `def main(params: dict)`；编译器不执行代码，也不校验 Python 语法。
- 参数名区分大小写且不能重复。`string` 接受插值文本；`number`、`boolean` 接受同类型固定值或 ref；`date-time` 接受毫秒时间戳或 ref，但运行时传给 `main` 的值是日期字符串。
- `userId` 使用单个用户值或 ref；`userIdList` 使用用户值/ref 数组或返回人员数组的 ref；`conversationId` 使用会话值/ref 数组或返回会话数组的 ref。DSL 中固定用户必须填写 `{userId, corpId}`，不能使用裸字符串或省略 corpId；编译后的 Python 参数只传该对象的 userId 字符串，人员列表则传字符串数组。固定群仍填写 `{group: cid}`，编译时解析为 openConversationId。
- 参数按声明顺序映射为内部 `param_1`、`param_2`，代码仍按声明名称读取，例如 `params["title"]`，不得直接依赖内部键。
- output 默认 `text`；`json` 必须提供不含 ref 的代表性对象/数组 `sample`，或显式 `IModelSchema` `schema`。两者同时提供时以 `schema` 为准。
- 不把令牌、口令等秘密写入 code 或 sample，应通过受控的上游 ref 参数传入。

`data.output.schema` 使用 SDK 的递归 `IModelSchema`，描述 `main` 返回值本身，不再包一层 `result`：

| 参数 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| `schema.type` | `object` / `array` / `string` / `number` / `boolean` | 是 | 每层模型都要声明。 |
| `schema.title` | string | 否 | 模型标题。 |
| `schema.description` | string | 否 | 模型说明。 |
| `schema.properties` | Record<string, IModelSchema> | `type=object` 时是 | 对象子字段；每个子模型递归遵守本表。 |
| `schema.items` | IModelSchema | `type=array` 时是 | 数组元素的单个模型对象。 |
| `schema.required` | string[] | 否 | 必填子字段名称列表。 |
| `schema.sortedProps` | string[] | 否 | 子字段顺序列表。 |

每层都要声明上述五种类型之一；`object` 必须有对象形状的 `properties`，`array` 必须有单个模型对象形式的 `items`，子模型遵守相同规则。`required` 和 `sortedProps` 若存在必须是字符串数组；后者描述字段顺序。不要把标准 JSON Schema 的 `$ref`、`oneOf` 或元组 items 当成这里已支持的类型表达方式。

例如，`output` 可写为 `{"type":"json","schema":{"type":"object","properties":{"total":{"type":"number"}},"sortedProps":["total"]}}`，下游引用 `$.python.result.total`。普通 sample 足以表达时优先提供代表性 sample；空数组或全为 null 的样本无法说明元素类型，需补充代表性元素或使用显式 schema。sample 和 schema 同时提供时，输出模型以 schema 为准，但两者仍分别接受输入合法性检查。

输出值（以下以 step id `python` 为例）：

| `output.type` | 字段 | 类型 | 含义与引用 |
| --- | --- | --- | --- |
| `text`（默认） | `result` | string | 代码执行结果：`$.python.result`。 |
| `number` | `result` | number | 数值结果：`$.python.result`。 |
| `boolean` | `result` | boolean | 布尔结果：`$.python.result`。 |
| `json` | `result` | sample 或显式 schema 指定的类型 | 结构化结果：`$.python.result`；实际声明了子字段时可引用 `$.python.result.FIELD_PATH`。 |
| `none` | 无 `result` | — | 不声明 `$.python.result`。 |
| 所有模式 | `errorType` | string | 代码执行出错时才有值：`$.python.errorType`。 |

节点形状示例：

```json
{"type":"Python","next":null,"data":{"params":[{"name":"title","type":"string","value":{"ref":"$.start.title"}}],"code":"def main(params: dict):\n    return {\"title\": params[\"title\"]}","output":{"type":"json","sample":{"title":""}}}}
```

## 8. Global Validation Rules

提交前必须同时满足：

1. 根版本、名称、trigger 和 steps 合法。
2. 只有一个 trigger，且所有 step type 受支持。
3. 字符串类型的连接目标存在，拓扑无环。每个条件节点含 2–8 个分支及唯一 default，至少一个 to 指向已有 step；容器总嵌套最多 5 层、循环最多 2 层。
4. 节点必填 data 完整，枚举值严格匹配大小写。
5. ref 结构正确且引用上游可用输出。
6. 条件使用 canonical AST，操作符合法，必要的 right 存在。
7. 所有字段值使用 primitive、ref 或受支持 wrapper。
8. Scheduled 使用规定格式；`weekdays` 使用 1～7 的整数或对应单字符数字字符串，其余数字字段遵循各自类型约束。
9. SendMessage 接收人容器是数组，数组项类型正确；卡片按钮满足起始触发表、更新目标一致性与流程绑定约束。
10. Python 参数和 output 与声明类型一致，JSON sample 不含 ref。
11. 不包含虚构的节点、字段、ID、URL、用户或密钥。

下一部分给出构建前的固定静态检查顺序、构建 issues 的修复协议和停止条件。


# Workflow DSL Final Check and Issue Repair

本部分用于新生成 DSL 的构建前自检，以及收到对应 DSL 的构建 issues 后的修复。它只规定 DSL 的检查与修复，不要求独立输出 DSL 审查报告。

## 1. 提交前静态检查

每次生成或修复后都从第 1 项重新检查。九类检查全部通过才可将完整 DSL 用于构建；静态自检不能代替服务端构建校验。

对应 Schema：检查 1–2 → §1–2；检查 3 → §2、§6–7；检查 4 → §3、§6–7 的输出值表；检查 5 → §4、§7.4；检查 6 → §5、§7.4–7.5；检查 7 → §6.7；检查 8 → §3.4、§7.6；检查 9 → §7.6。生成时采用 Schema 标注的生成格式，兼容输入只用于理解已有 DSL 和 issues。

### 1. JSON and Version

- 结果能被严格 JSON 解析。
- 结果只有一个 JSON 根对象，没有代码围栏、注释或说明文字。
- `version` 精确等于 `workflow-dsl/v1`。

### 2. Root Fields

- `name` 是非空字符串。
- `steps` 是非空对象而不是数组；先建立其 key 的 step id 集合。
- `trigger` 是存在的 step id。
- trigger 指向的节点属于受支持 trigger，且整个流程只有一个 trigger。

### 3. Nodes and Data

- 每个 `type` 都在 Schema 的合法节点列表中。
- 每个节点只使用其定义的 data 字段。
- 必填字段存在且类型正确。
- `WhenRecordMatchCondition` 允许同一记录重复触发；“仅首次满足”或“只通知一次”的需求已有明确的去重规则，不能只选该触发器就认为满足需求。
- 按 Schema §3.7 核对每个位置的静态类型、单个 ref、文本混排和富文本能力；不因底层 Schema 是 string 就开放所有文本能力。
- `sheetId`、`formViewId`、`mustHaveFields`、`timeFieldId`、`buttonFieldId`、`updatedFields[]`、`outputFields[]`、`UpdateRecord.target.step` 等资源或字段选择使用固定 ID；`FindRecords.terminateIfNotFound` 为固定 boolean；Loop 的 `separator` 为固定非空字符串，range 参数及 `maxRuns` 为固定安全整数，`allowDuplicate` 为 split_text 模式的固定 boolean。这些位置不接受 ref，也不套用其他节点的字符串兼容规则。例外：`UpdateRecord.target.rowId` 可以是固定记录 ID 或合法 ref，见 Schema §3.7。
- 枚举值大小写完全一致。
- step key 唯一；生成时 step 对象内不写 `id`。
- `Python.code` 定义 `main(params: dict)`；参数使用语义名称，JSON 输出提供 sample 或显式 schema，代码、sample 和 schema 不包含秘密。

### 4. References and Values

- 普通 ref 只包含 `ref` 字段，不接受 `title` 或其他字段；标题、字段值、条件、接收人、HTTP/Python 参数均遵守此约束。HTTP JSON body 中仍只有精确的 `{ref}` 作为引用转义。
- `SendMessage.title` 混排采用 SoltText 的纯文本 / 引用子集：`{text}`、严格的 `{ref}`，也接受裸字符串/数字/布尔值；数组混排编译为一个字符串，单个数字/布尔按原类型写入。单对象标题和标题数组都不接受 `{ref,title}`；`mention` / `composite` 只用于正文完整 SoltText。
- ref 指向上游 step、Loop 当前项或合法系统变量。
- 按 Schema §6–7 中每个节点参数后的“输出值”表核对字段、类型及引用路径；对条件输出和动态字段，以最终构建得到的输出 Schema 为准。
- 普通文本和数字字段优先使用类型相符的裸值或单个 ref；日期、用户、群、选项和链接使用 Schema §3.3 指定的结构。新生成和修复提交优先使用规范写法，不保留 `{text}`、`{string}`、`{number}` 等输入兼容别名。文本插值数组允许裸字符串、数字、布尔值；SendMessage.content 的 SoltText 仍遵循独立结构。
- `HttpRequest.timeout` 可用 1～180 的固定整数或类型相容的数字 ref；固定值不生成数字字符串，见 Schema §7.8。
- `FindRecords.outputFields` 非空并包含下游引用的记录字段；节点级数量使用 `$.find.recordCount`（number），不加入 `outputFields`，不写成 `records.length`、`recordCount[*]` 或 `recordCount.number`。仅在最终输出 Schema 声明时引用；无匹配记录仍需执行后续动作时显式设置 `terminateIfNotFound: false`。
- HTTP JSON 引用路径直接对应 sample；不默认添加 `.result`。Python 结果才使用固定的 `.result` 输出层。
- Python 输出按声明类型引用 `result` 或 `result.FIELD_PATH`，不引用内部 `param_*` 键。
- 写字段的值是与目标类型匹配的 primitive、ref、单一合法 wrapper；仅文本字段可使用裸插值数组，link.url/text 也可各自混排。人员、群、部门、选项数组仍是集合。
- 混排中的每个 ref 仍需通过上游范围和输出路径校验，非文本目标不能借混排绕过类型约束。
- 消息正文的 text/ref/composite/mention 由构建器转为 ASL；不擅自加入 bold、HTML 或任意 ASL。表格 richText 的 value.richtext 尚无 DSL 输入，不能用消息 SoltText 代替。
- HTTP JSON body 的嵌套数组保留 JSON 语义，不当作插值数组拼接。
- 未虚构 sheetId、fieldId、viewId、flowId、用户、群、URL 或密钥；未将本文的占位值、`sheet_1`、`staff_1`、`example.com` 等示例值复制到可创建的流程。

### 5. Conditions

- 每个条件都是对象：规则只允许 `left`、`op`、`right` 字段；组合只含 `and` 或只含 `or`，值为非空条件数组。
- 每条规则必填 `left`、`op`；生成时 `EXIST`、`UN_EXIST` 省略 `right`，其他操作符必填 `right`。
- 文本比较的右值可用插值数组，编译为一个字符串；`ANY_OF`、`NONE_OF` 的 `right` 不能写插值数组，多选、人员等多值字段的包含判断用 `{ option: [...] }` 等值列表包装。
- 已根据字段元数据或上游输出 Schema 确认左侧类型，操作符属于该字段支持的集合；元数据提供 `filterOperators` 时，左值为当前表 fieldId 的条件必须使用该字段声明的操作符；未根据右值外观推断字段类型。
- 日期“等于”使用 `DATE_EQ`；静态日期右值是数字毫秒时间戳，动态日期右值是指向时间戳输出的 ref。显式 `{ date }` wrapper 内也遵守这一规则。
- 固定日期右值是数字，不带引号；不因普通文本看起来像数字而改类型。标量日期比较的右值 ref 必须为标量，数组不能自动取首项。
- 未将相对日期或时分秒比较需求改写成默认按天的固定日期比较；当前 DSL 尚未开放相对日期和比较精度参数。
- `ConditionBranch` 的所有规则，包括嵌套规则，`left` 都是只含 `ref` 的对象。
- `UpdateRecord` 的匹配条件写在 `data.target.where`；条件中没有运行时的 `record.condition`、`item/group`、`value.string` 或 `value.object.dateMatch` 结构。
- 没有旧版 `conditions/conjunction`、`operands/operator`、顶层条件数组或字符串。

### 6. Branches and Topology

- 普通终止节点生成时写 `next: null`。`next` 和 `branches[].to` 的字符串值都属于 step id 集合；Loop 的 `loopEntry` 必须是非空的已有 step id。
- `ConditionBranch.next` 填公共后继 step id，无公共后继填 `null`；各分支内部末端写 `next: null`。
- `branches` 是 2–8 项的数组，含至少一个普通分支和恰好一个 default；每项只写必填的 `id` 和可选的 `to`。
- 每项 `id` 非空且唯一；default 位置不限，其他分支均不满足时才执行。
- `to` 填分支入口 step id；省略或填 `null` 表示无分支内部动作，之后仍继续公共 `next`，包括 `default`。
- 至少一个分支的 `to` 指向已有 step；所有分支都省略 `to` 或填 `null`（含两者混用）非法，即使本节点有公共 `next`。
- `data.conditions` 是对象，key 与非默认分支 id 一一对应，value 是分支条件；不写 `default`，不把表达式直接放在 `conditions` 下。
- Loop body 末尾没有回指 Loop 或祖先节点。
- 整个拓扑无环。
- 每个 step 都能从 trigger 到达。
- 每个非 trigger step 最多只有一个显式入边；公共动作只写在条件节点的 `next`，不要从各分支重复连接。
- 容器总嵌套最多 5 层，循环最多 2 层；进入分支体或循环体增加嵌套，公共 `next` 保持当前外层。
- 多个普通分支可能同时满足且影响业务结果时，已取得选择规则或按明确需求改为互斥条件；不得自行按排列顺序推断。
- 业务依赖 Loop 的终点包含性、序号起点、超过 maxRuns 的处理或去重效果时，已取得运行时执行约定。

### 7. Scheduled

- `time` 是 `HH:mm` 字符串，不是 `{hour, minute}` 对象。
- `at`、`startAt` 是 `yyyy-MM-dd HH:mm:ss`。
- `weekdays` 是 1 到 7 的非空整数数组；1 表示周一、7 表示周日，不生成星期名称或数字字符串。
- 月度 `days` 可为 1 到 31 的非空整数数组，或单个 `last_day`、`first_workday`、`last_workday`；数字不生成字符串。
- `every` 是正安全整数，`unit` 是合法枚举，minute interval 至少为 10；不生成数字字符串。
- cron `expression` 是六段 Quartz 表达式，可追加年份（1970–2099）；本地支持数字、列表、升序区间、`*`、`?` 和 `/N` 步进。任意相邻触发时间至少间隔 10 分钟；Quartz 星期 1 表示周日，2 表示周一。`timezone` 是非空字符串。

### 8. Message Receivers

- `to.users` 和 `to.conversations` 若存在，必须是数组。
- 至少一个接收人数组非空。
- users 项是 `{userId, corpId}` 或 ref，不能是裸字符串。人员字段和条件使用 `{user: {userId, corpId}}`，多人数组放在 user 内。
- conversations 项是 `{group}` 或 ref，不能是裸字符串。

### 9. Message Buttons

- `buttons` 最多三个；`name` 非空且不超过 20 个字符。可选的 `id`、`clickedButtonName` 不使用时省略，不能传空字符串。
- `link` 按钮不要求触发表。
- `action.type="link"` 时，`action.url` 是非空字符串、合法 ref 或非空文本混排；`[""]`、`[{"text":""}]` 等全部为空文本的混排非法，不能用来占位。
- `updateRecord` 和 `flow` 都要求触发器是 Schema §7.6 的六种表记录触发器之一，且触发表（`steps[trigger].data.sheetId`）是非空真实 sheetId。前置动作选表和 Loop 当前项不满足此条件，`Scheduled` 也不能通过额外添加 sheetId 满足它。
- `updateRecord` 按钮只填写非空的 `values`；字段属于触发表且允许在更新记录场景写入。`action.sheetId` 不需要填写，传入也会被忽略。目标固定为触发记录，不能指向前置动作记录。
- `flow` 按钮的 `flowId` 必须属于触发表可绑定的已启用按钮触发自动化。
- action 只包含所选类型定义的字段；`link` 不使用 `onceClick: true`。
- `exclusiveClick` 放在 `SendMessage.data`，设为 true 时所有非 link 按钮均为互斥的一次性按钮。
- `onceClick` / `exclusiveClick` 只生成布尔值；link 按钮不能设置 `onceClick: true`。
- 当前 DSL 不支持 `createRecord` 卡片按钮。
- 不能为了通过验证而擅自更换触发器、删除按钮业务或把更新改成新增；无法表达时返回限制及所需信息。

## 2. 构建 issues 修复协议

收到构建 issues 后，用对应的完整 DSL 和原始业务目标修复。若这两项仍在当前会话中，沿用它们；若修复任务在新会话接续，先取得该次构建所用的完整 DSL、原始业务目标和 issues。版本关系不清时返回缺口，不把其他版本的 issues 套在当前 DSL 上。

按以下顺序处理一批 issues：

1. 先看本批所有 issues，区分明确的 DSL 问题与环境、保存或发布问题。构建未通过却没有可定位的 DSL issue 时，不猜修法，报告缺少修复依据。
2. 按 `path` 把 issue 定位到 DSL 子树，先修结构与拓扑，再修枚举、引用、字段类型和业务约束。读取 `detail.expectedShape`、`allowedValues`、`knownReferencePaths`、`expectedTypes` 等字段时，以本次返回的实际值为准。
3. `detail.repairability=agent` 可能只是服务端对未归类 issue 的兜底值，不代表已确认可由 Agent 修复；仍须按 `code/path/detail` 与 Schema 核对，确保不缺真实上下文、不改变业务目标。`context` 表示先补充上下文；`runtime` 表示交由运行环境处理。缺少 `repairability` 时也按相同证据判断；不能确定就停止。
4. 只修改有依据的最小子树，保留触发时机、动作顺序、目标表、条件含义和接收人。若某项修复需要删业务动作、改成恒真条件、换触发器或猜 ID，返回能力或上下文缺口。
5. 修改后对**完整 DSL**重新执行第 1 节九类静态检查。修复产物仍是完整 DSL，不是子树或补丁，供后续构建。若同一 code/path 在修复后仍出现且没有新证据，不重复同样修改；报告该 issue、影响和需要补充的信息。

### 常见 issue 的处理入口

| issue code | 处理方式 |
| --- | --- |
| `invalid_version`、`invalid_steps`、`empty_steps`、`missing_trigger` | 根据原需求补全 v1 根结构与唯一 trigger；不能创建无业务含义的占位节点。 |
| `invalid_trigger_count`、`unknown_step_type` | 先核对原业务目标；多个触发器或未支持节点无法自动等价转换时返回能力缺口，不任意删除或改成 action。 |
| `unknown_next_step`、`unknown_branch_target`、`missing_loop_entry`、`unknown_loop_entry` | 对照完整 step id 清单与业务顺序修连接；只有确实结束或无分支内部动作时才填 `null`。 |
| `cyclic_step_topology`、`unreachable_step`、`unsupported_branch_reconvergence` | 保留执行顺序并修拓扑；公共动作只放条件节点的 `next`，分支或循环体末端为 `null`。无法判断孤立节点是否有业务语义时先询问。 |
| `empty_branch_targets`、`invalid_branch_count`、`invalid_default_branch`、`branch_next_conflicts_with_default_branch` | 先核对每个分支的业务动作和公共后继；不靠删除条件节点、合并分支或清空公共 `next` 消除错误。 |
| `invalid_branch_conditions`、`unexpected_branch_condition`、`missing_branch_condition` | `data.conditions` 的 key 与每个非默认 `branches[].id` 一一对应；条件 left 全部用 ref，不写 default 条件。 |
| `invalid_ref_path`、`unknown_ref_step`、`unknown_ref_path`、`reference_type_mismatch` | 从本次上游 `outputSchema` 和 `knownReferencePaths` 选合法路径，核对标量/数组及目标类型；不能从字段标题或示例猜路径。 |
| `unknown_field_id`、`missing_condition_type_context`、`missing_time_field_context` | 向调用方取得目标表真实 fieldId、字段类型、筛选能力或日期字段 latestId；不以显示名或右值外观猜测。 |
| `invalid_condition_shape`、`empty_condition_expr`、`missing_condition_right` | 保留原 AND/OR 与比较语义，改为 Schema §4.1 的规则或非空组合；不能改成存在性判断或恒真条件。 |
| `invalid_condition_op`、`invalid_condition_operator`、`invalid_date_condition_operator`、`invalid_date_value` | 区分操作符不在全集、字段不支持和日期类型不匹配；按 `allowedValues` 与真实字段类型选择，日期等于用 `DATE_EQ` 和毫秒时间戳或日期 ref。 |
| `missing_schedule_*`、`invalid_schedule_*`、`schedule_interval_too_short` | 按所选 mode 补齐格式与字段；若原需求间隔小于 10 分钟，返回能力缺口，不擅自放大间隔。 |
| `invalid_message_receiver_array`、`empty_message_receivers` | 合法用户/群值放入对应数组；缺真实接收人时请求上下文，不任意指定用户或群。 |
| `message_button_requires_sheet_trigger` | 触发器不是 Schema §7.6 的六种表记录触发器（如 `Scheduled`）。不为通过校验更换触发器、补 sheetId 或改用前置动作选表；业务目标无法满足时返回能力缺口。 |
| `message_button_field_not_writable` | `values` 中的字段不属于触发表或不允许在更新记录场景写入。不为通过校验改换更新字段或更新目标；业务目标无法满足时返回能力缺口。 |
| `invalid_message_button_flow`、`message_button_flow_service_unavailable` | 获取触发表真实可绑定流程列表；服务不可用时保留原意并交调用方处理，不猜 flowId。 |
| `invalid_http_timeout`、`invalid_dsl_value`、`invalid_solt_text` | 根据 `path` 先判定该位置是固定值、ref、集合、文本混排还是 SoltText，再按 Schema 的生成格式局部重写。 |

表中没有列出的 code 仍按 `path`、`detail` 和 Schema 处理；如果没有足够证据能保留原业务语义，停止修复并返回缺口。创建、发布或运行环境错误不属于 DSL 修复，不因其出现而改写 DSL。

## 3. 停止条件

下面任一项成立时停止成功产出，返回具体缺口，而不是提交一个看似可创建的 DSL：

| 情况 | 返回什么 | 禁止的代替做法 |
| --- | --- | --- |
| 缺少真实资源 ID、字段类型、可写性或动态输出路径，且无法查询 | 缺失项、所属表/节点、需要调用方提供的上下文 | 猜 ID、把字段显示名当 ID、复制示例值 |
| 需求超出 Schema 的节点、值或按钮能力 | 原需求片段、当前 DSL 限制 | 发明节点、换触发器、把点击后动作改成自动动作 |
| 业务依赖未确认的分支或 Loop 执行语义 | 需要确认的执行规则及其影响 | 假定第一个匹配分支、假定 range 包含 end、猜去重效果 |
| issues 与最近提交的 DSL 不对应，或静态检查仍有结构、引用、类型或拓扑问题 | code/path、影响、缺失的输入或业务决策 | 删除业务动作、改成恒真条件、提交未完成草稿 |
| 收到运行环境、保存或发布错误，而非 DSL issues | 原始错误及需要核实的状态 | 将其当作 DSL issue 改写业务内容 |

例如“每 5 分钟运行”不能擅自改为每 10 分钟；`Scheduled` 触发的消息卡片不能用 `updateRecord` 更新查询到的记录。两者都应返回能力缺口，让用户决定是否调整需求。

## 4. DSL 产物

生成和修复的产物始终是一个完整、严格可解析的 `workflow-dsl/v1` JSON 对象，不在 DSL 根对象中加入解释、校验状态或额外字段，也不把构建产物当作 DSL。不要仅凭静态自检声称服务端构建已通过。

无法生成或修复时不要输出占位 DSL。用简短文字列出：无法满足的需求或 issue 的 code/path、实际限制、需要补充的真实上下文或业务决策。没有确认依据时明确说明未知，不把静态检查描述为服务端校验通过。

可用固定格式收尾：`无法完成：<需求片段或 issue code/path>；依据：<Schema 小节与具体限制>；需要补充：<真实上下文或用户决策>`。没有需要补充的内容时省略最后一项，不编造依据。
