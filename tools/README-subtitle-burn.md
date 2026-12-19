# 批量烧录中英双语字幕

[subtitle_burn.py](subtitle_burn.py) 把已有时间轴的 SRT 字幕烧进画面，输出 **1080×1920、9:16、H.264 MP4**。中文白字在上，英文浅金色在下。画面等比缩放后补黑边，不裁掉左右内容。保留第一条音轨并转 AAC，无音轨的输入仍为静音。

## 先检查环境

Python 3.10+，仅使用标准库。另需 [FFmpeg](https://ffmpeg.org/download.html)，构建应包含 [ass 滤镜](https://ffmpeg.org/ffmpeg-filters.html#ass)、libass、libx264 和 AAC 编码器。安装可显示中英文的字体。脚本不会下载依赖、上传视频、识别语音或自动翻译。

```sh
ffmpeg -version
ffmpeg -hide_banner -h filter=ass
ffmpeg -hide_banner -h encoder=libx264
python tools/subtitle_burn.py --help
```

## 准备字幕

每个视频可选以下任一方式。批量匹配时优先选完整的双文件组合。文件编码使用 UTF-8，带 BOM 也可以。

```text
clips/
  01 读帖.mp4
  01 读帖.zh.srt
  01 读帖.en.srt
  02 分镜.mov
  02 分镜.srt
```

1. **两份 SRT**　中文用 `.zh.srt`，英文用 `.en.srt`。各按自己的时间轴显示，条数和时间可以不同。
2. **一份双语 SRT**　每个时间段第一行正文为中文，其余行合并为英文。段与段之间留一空行。例如下面这段可以保存为 `02 分镜.srt`。

```text
1
00:00:00,200 --> 00:00:02,500
先把“高级感”三个字删了。
Start by removing the word “premium”.

2
00:00:02,500 --> 00:00:05,500
第三秒，画面里应该出现什么？
What should we see at three seconds?
```

## 从仓库根目录运行

```sh
# 批量匹配同目录字幕，默认写入 clips/burned/
python tools/subtitle_burn.py clips

# 视频与字幕分开放置，另指定输出目录
python tools/subtitle_burn.py clips --subs-dir captions -o exports

# 单个视频，显式指定两个不同名称的字幕文件
python tools/subtitle_burn.py "clips/01 读帖.mp4" --zh "clips/01 读帖.zh.srt" --en "clips/01 读帖.en.srt"

# 单个视频，显式指定一份双语字幕
python tools/subtitle_burn.py "clips/02 分镜.mov" --srt "clips/02 分镜.srt" -o exports
```

| 选项 | 用法 |
| --- | --- |
| `--ffmpeg` | 不在 PATH 时，指定完整路径，例如 `--ffmpeg "D:\ffmpeg\bin\ffmpeg.exe"` |
| `--font` | 使用已安装的字体族名。Windows 默认 Microsoft YaHei，macOS 默认 PingFang SC，其他系统默认 Noto Sans CJK SC |
| `--subs-dir` | 改用指定目录查找同名字幕，不能和显式字幕路径混用 |
| `-o`、`--output-dir` | 输出目录。文件名保留原扩展名，例如 `01 读帖.mp4.1080x1920.mp4` |
| `--overwrite` | 允许替换已生成的同名成片。默认遇到已有输出就报错，保留原文件 |

只处理输入目录第一层的 MP4、MOV、M4V、MKV、WebM、AVI、TS。每条视频独立编码，单条失败不会中断整批。先在临时目录完成再替换输出。全部完成返回 0，有文件失败返回 1，参数或依赖检查出错返回 2。

## 怎样验收

1. 先试一条，暂停检查中文、英文、断行和遮挡。长句应在 SRT 里按语义拆分，单条字幕过长可能超出画面。
2. 画面出现方框时先检查系统字体。若提示缺少 ass 滤镜，换用含 libass 的 FFmpeg。字幕时间保持原始时间轴，转换到 ASS 时四舍五入到百分之一秒。
3. 用 `ffmpeg -hide_banner -i "成片路径.mp4" -f null -` 查看视频尺寸和音轨。字幕已写入像素，播放时不能单独关闭。

2026-12-19 在 Windows、Python 3.12.16、FFmpeg 9.0.2 上用两段 4 秒测试片验证。横屏有声片配两份不同时间轴的 SRT，竖屏静音片配一份双语 SRT。输出均为 1080×1920；检查了字幕出现前、显示中和结束后的帧，也核对了音轨。
