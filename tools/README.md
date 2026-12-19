# Muse 效率工具

两个脚本可独立使用，Python 部分只依赖标准库。命令均从仓库根目录运行。

| 工具 | 先跑一遍 | 核查与限制 |
| --- | --- | --- |
| [赏金任务扫描](README-bounty-scanner.md) | `python tools/bounty_scanner.py --once --export-json --data-dir ./data` | 只读公开来源。先看日志中的跳过原因，再导入 JSON |
| [双语字幕烧录](README-subtitle-burn.md) | `python tools/subtitle_burn.py clips` | 需要带 libass 的 FFmpeg 和现成的中英 SRT，输出竖版 1080×1920 |

频繁复用前，先用少量数据核对结果。请将实际任务记录、webhook 地址、原片和成片留在本地。
