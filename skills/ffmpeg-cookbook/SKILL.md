# ffmpeg 滤镜链调试手册（ffmpeg 9 / Windows）

## 适用场景
需要构建或调试 ffmpeg 滤镜管线（去重改写、切片、贴字幕/水印、变焦微动等），症状为：
- 命令 rc=0 但产出文件不对（分辨率/内容不符）；
- rc≠0 且报错指向滤镜参数解析；
- 升级 ffmpeg 大版本后旧命令失效。

## 前置条件
- 可用的 ffmpeg 9.x（确认 `ffmpeg -version`）；
- Python 解释器（调试脚本载体）；
- 目标视频规格已知（分辨率、编码、目标字体路径）。

## 三类高发坑（先查这三处，命中率最高）

### 1. drawtext 的 fontfile 在 Windows 路径下报参数解析错
**症状**：rc≠0，报错指向 drawtext 内部参数被截断。
**原因**：Windows 路径的 `C:` 冒号是 ffmpeg 滤镜参数分隔符。
**修复**：整个值加单引号 + 转义冒号：
```
drawtext=fontfile='C\:/path/to/font.ttf':text='一些文字':fontsize=48:borderw=4
```
text 内容同样用单引号包裹。

### 2. zoompan 静默降分辨率（最坑）
**症状**：整条链 rc=0，产出文件却是 1280x720 横屏，与源片和其余滤镜无关。
**原因**：ffmpeg 9 的 zoompan 默认 `s=1280x720`，不显式传 s 就覆盖输出尺寸。
**修复**：显式 `zoompan=z='min(zoom+0.0002,1.08)':d=<frames>:s=1080x1920`（s 写目标分辨率）。
**取证方法**：先跑 bare 冒烟——只接 zoompan 不接其他滤镜，ffprobe 产物即见 1280x720。

### 3. `-vsync` 在 ffmpeg 9 已移除
**症状**：rc≠0，报 unknown option。
**修复**：改用 `-fps_mode passthrough`（按需选 cfr/vfr）。

## 标准排障流程（按序执行）

1. **断言产出，别信 rc**。对产物跑 ffprobe，核对 resolution/codec：
   ```python
   subprocess.run(["ffprobe","-v","error","-select_streams","v:0",
     "-show_entries","stream=width,height,codec_name","-of","json", out])
   ```
2. **合成源片**。用 testsrc + sine 生成带目标规格的样片（如 720x1280 h264+aac），摆脱对真实素材的依赖：
   ```
   ffmpeg -f lavfi -i testsrc=size=720x1280:rate=30 -f lavfi -i sine -t 90 -c:v libx264 -c:a aac sample.mp4
   ```
3. **单滤镜冒烟**。把可疑滤镜单独跑一遍（bare chain），ffprobe 断言。zoompan/drawtext 这类有默认值副作用的滤镜必须单独验。
4. **模块产出 vs 手跑对照**。把代码里拼出的 filter 链打印出来，用同一源片手工 ffmpeg 跑一遍，对比差异——能区分「链拼错」还是「ffmpeg 行为不符预期」。
5. **增量二分**。链很长时按滤镜逐个累加定位；注意**增量拼接时不能按裸冒号/空格 split**（会把 drawtext 引号里的值切坏）。

## 判定标准
- 每个滤镜单独冒烟 ffprobe 通过；
- 完整链在合成源片上产出分辨率/编码符合预期；
- 真实素材端到端产物与断言一致。

## 常见失败与处理
- rc=0 但产出像源片副本（滤镜没生效）→ 检查 `-filter_complex` 与 `-map [vo]` 的标签是否配对，先用 ffprobe 断言分辨率确认是否 zoompan 默认值作祟。
- 断言拿到 None → 自检脚本读错了嵌套结构，先打印完整结果 dict（如 `{ok, limit, overlap, problems}`）再取字段。
- 中文路径报错 → 用 ASCII 片段 glob 定位根目录取真实路径，调试脚本一律写 .py 文件再执行（PowerShell 包装会吞 `$` 与引号）。

## 失效条件
ffmpeg 非 9.x 时 -fps_mode 等参数不同（旧版用 -vsync）；但 zoompan 默认 s=hd720、drawtext 转义规则跨版本基本一致，可先按本手册试。
