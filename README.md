# chalk-irasutoya-handdraw

把表情包里熟悉的 Irasutoya 日系插画感，做成有隐喻、有口播、有同步粉笔声的科普短视频。

An Irasutoya-inspired agent skill for chalkboard psychology videos, with AI-generated visual metaphors, voiceover, synchronized writing sounds and matching covers.

![横版封面示例](docs/cover-landscape.jpg)

## 画风来源与特点

这个 skill 参考 Irasutoya（いらすとや）那种常见于网络梗图与表情包的日系插画感，结合深绿黑板、暖白粉笔线和隐喻叙事。Irasutoya 的作者是日本插画师みふねたかし（Takashi Mifune）。本项目的演示插画通过 AI 生成并在本地排版，项目由维护者独立开发。[Irasutoya](https://www.irasutoya.com/) · [网络梗图中的使用](https://knowyourmeme.com/memes/sites/irasutoya)

Irasutoya 官方素材按照其使用条款免费提供，作者保留著作权。直接使用官方素材时按其具体条件处理，代码的 MIT 许可适用于本仓库的代码和文档。[官方使用条款](https://www.irasutoya.com/p/terms.html)

## 看效果

![粉笔动画预览](docs/preview.gif)

[完整静音视频预览](docs/preview.mp4) · [六镜头插画示例](docs/storyboard.jpg) · [竖版封面示例](docs/cover-portrait.jpg)

## 能做什么

- 从选题或已有文案开始，生成脚本、语义分镜与完整视频。
- 默认采用中高复杂度隐喻插画，每镜一个核心隐喻，配约 3–5 组关联道具或情境细节。
- 制作前询问横版 16:9 或竖版 9:16，分别排版插画、标题、字幕与封面。
- 选择 AI 配音或用户录音。AI 配音先播放 A 云希、B 云健两段样音，用户选定后再生成正式口播。
- 标题渐入渐出，字幕采用思源黑体 Heavy、单行短句、无标点、零描边和轻微投影。
- 渲染器记录真实落笔帧，以同一帧时钟门控真实粉笔录音。30fps 时同步分辨率为约 33ms。
- 完整视频配套横竖版封面，并可把封面作为一帧放在成片开头，音频和字幕同步顺延。

## 安装

从 [Releases](https://github.com/ein1x1/chalk-irasutoya-handdraw/releases/latest) 下载 ZIP，将其中的 `chalk-irasutoya-handdraw` 文件夹放入使用平台的 skill 目录。

Codex 可使用以下路径。

```bash
git clone https://github.com/ein1x1/chalk-irasutoya-handdraw.git ~/.codex/skills/chalk-irasutoya-handdraw
```

WorkBuddy 本地 skill 目录可使用 `~/.workbuddy/skills/chalk-irasutoya-handdraw`。其他支持 `SKILL.md` 的 Agent 可按各自平台的安装方式使用。

## 开始使用

```text
使用 $chalk-irasutoya-handdraw
选题是为什么越想睡着反而越清醒
做一条约 50 秒的横版视频
先给我听两个男声 再让我选择
我会提供 BGM 和真实粉笔书写音效
```

也可以直接说“帮我推荐几个心理学选题”。制作过程中会先确认画幅、配音来源与音色。

## 运行环境

本地渲染需要 Python 3.10+、FFmpeg 和 ffprobe。Python 依赖如下。

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 scripts/check_environment.py
```

图片生成、选题核查、TTS 或语音对齐由所在 Agent 平台的可用能力完成。公开包由使用者提供可用于相应用途的 BGM、真实书写录音，以及本机可用的思源黑体 Heavy 字体文件。音乐可以放入 `assets/bgm/default_bgm.mp3`，也可以直接向 Agent 提供文件路径。

## 脚本入口

完整工作流见 [SKILL.md](SKILL.md)。单段图像可通过统一入口生成粉笔动画。

```bash
python3 scripts/run_pipeline.py scene.png work/scene \
  --theme '把睡眠当成必须及格的考试' \
  --duration-ms 8000 --ink-ratio 0.5 \
  --sfx-sample chalk-writing.wav
```

`scripts/compose_short.py` 合成多分镜和音轨，`scripts/finish_text_layers.py` 添加标题与字幕，`scripts/prepend_cover.py` 将封面作为恰好一帧放到开头。具体参数和项目格式见 [完整制作流程](references/full-video-production.md)。

## English quick start

Install the folder in your agent's skills directory, invoke `$chalk-irasutoya-handdraw`, and provide a topic. The agent asks for portrait or landscape format and lets you audition two male voices before producing the full voiceover. Local rendering uses Python, Pillow, NumPy, OpenCV and FFmpeg. Image generation, TTS and alignment are supplied by your agent environment. Bring your own licensed music, recorded writing sounds and a Source Han Sans Heavy font file.

Code and documentation are MIT-licensed. See [asset provenance](ASSETS.md) for the reference images, generated examples and voice samples.
