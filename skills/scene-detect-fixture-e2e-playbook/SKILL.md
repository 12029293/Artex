# 场景检测+转写类管线模块的合成测试片 E2E 验收流程

为基于 scenedetect（ContentDetector）+ 语音转写（ASR）的高光提取/混剪管线模块（DramaClip 引擎类）构造测试素材、跑通端到端链路、对齐下游契约并完成 self-test + doctor 验收。

## 前置条件
- 宿主项目（run.py doctor / stage 调度器架构）中该模块已落地，`module.json` 已置 `"placeholder": false`。
- 本机 vendor python 可用，`pywin32` 已装（`python -c "import win32com.client"` 应输出 ok）。
- ffmpeg/ffprobe 在 PATH。
- 脚本一律用 `python -X utf8` 执行，避免中文日志乱码；脚本文件用 Write 工具落盘（Windows shell 无 heredoc）。

## 步骤

### 1. 构造合成测试片（决定成败的一步）
写一个 `e2e_vN.py` 构造器，产出符合真实形态的测试源片：
- **硬突变**：每段内容之间插入 **2s 纯黑帧**，黑<->彩帧切换 scene_score≈1.0，必然超过引擎阈值。⚠️ 引擎侧阈值通常硬编码不可调（DramaClip 的 scene_detector 硬编码 `_DEFAULT_THRESHOLD=30.0`），**纯 testsrc2 连续画面检出 0 切点，引擎直接判 "no available material"**——这是最常见的假失败。
- **语音**：每段配 SAPI TTS 生成中文语音并混入（保证 ASR 有内容），底噪可用 sine。
- 底板 ffmpeg `testsrc2` + `sine`，按目标分辨率（如竖屏 576x1026）与 h264+aac 编码，每"集"一个 mp4。
- 命令模板（PowerShell 下运行，路径写绝对路径）：
  `& "<vendor_python>" -X utf8 <绝对路径>\e2e_vN.py`

### 2. 跑 e2e 真链路
- 调模块真实 job 通道（不是直调函数），产出 highlights.json。
- 判定：exit=0、`count>=1`、clip 视频文件存在、wav 有时长。
- 若报 "no available material"，先回到步骤 1 检查测试片是否真的有突变（不要去调引擎参数——调不了）。

### 3. 对齐下游契约字段（不要猜，从代码反推）
1. grep 下游 stage 的 runner/工具库，取它**实际读取**的字段：搜 `.get("`、`want = [...]`、字段名字面量。
   （DramaClip 管线实测 stage3 去重读：`clip.get("ep_no")`、`clip.video or clip.source`、`clip.status`、`clip_id`、`start/end`、`hook_line`、`segments[0].subtitle`、`drama.cid`）
2. 写 diff 脚本逐键对照基准实现（wb 版）的同名产物：顶层键 + clip 级键各打一遍。
3. 缺的字段在 `build_clip_entry` 处补齐（如 `ep_no/source/start/end`），重跑 e2e，打印关键行确认字段到位。

### 4. 改造模块内置 `_make_source`（self-test 用）
把 self-test 的 `_make_source` 同样升级为「TTS 语音 + 2s 黑帧硬切」结构，否则 self-test 的真链路两项（exit=0、count>=1）会持续失败。改完跑：
`<module.py> --self-test`
判定：全部 PASS（含真链路两项）。

### 5. doctor 与证据落库核验
- `<module.py> --doctor`：应显示引擎已连通（如 "DramaClip 探测：v0.2.6 已连通"）且模块接入 OK。
- 引擎把场景结果写进工作目录 `.dramaclip-data/data.db`（sqlite）。写小脚本用 `sqlite3` 查 scenes/conflicts 表，拿到「检出 N 个场景 + 边界时间戳 + 冲突评分」的硬证据，不只信 stdout：
  判定示例：`ep 1 dur 18.2 scenes 3 [[0.0, 6.08], [6.08, 12.16], [12.16, 18.24]]`

## 常见失败与处理
| 现象 | 根因 | 处理 |
|---|---|---|
| 真链路判 "no available material" | 测试片无超阈值突变（纯 testsrc） | 加 2s 黑帧硬切 |
| self-test 真链路两项失败 | `_make_source` 造片无突变无语音 | 同步升级 `_make_source` |
| 下游读不到 ep_no/source 等 | 产物字段按文档写而下游读的字段不同 | 按下游代码 grep 清单补齐 |
| 用脚本切片替换改文件后 Traceback | find 锚点不唯一吃掉文件头 | 改用 Write 全量重写，改后 grep 验证文件头存在 |
| Python 中文日志乱码 | Windows 代码页 | 加 `-X utf8` |

## 失效条件
引擎改用非 ContentDetector 检测算法或阈值改为可配置时，黑帧硬切参数与 scene_score 数值需重测；下游 stage 重构后字段清单需重新 grep。
