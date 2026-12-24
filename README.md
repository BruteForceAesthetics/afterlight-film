# Afterlight Film · 把照片拍成回忆短片

**一个面向 Codex 的中文 Skill。** 从照片里找出故事，按这台电脑能承受的工作量，完成分镜、三维镜头、剪辑和复看。

**《等我一下》 · 34 秒精选 · 1080p · 无声**　[查看海滩剧照](docs/still.jpg)

https://github.com/user-attachments/assets/3150377e-af5d-4de7-8659-406dbbe7b432

**[下载 Skill](https://github.com/BruteForceAesthetics/afterlight-film/releases/download/v1.0.0/afterlight-film-v1.0.0.zip)**　·　**[下载全片 · 1080p 无声版](https://github.com/BruteForceAesthetics/afterlight-film/releases/download/v1.0.0/Afterlight-2026-1080p-silent.mp4)**　·　[看制作复盘](docs/making-of.md)　·　[阅读 Skill](skills/afterlight-film/SKILL.md)

全片 4 分 54.5 秒，24 fps，180.5 MB。公开版保留全部 7,068 帧，移除了声音。预览、全片与剧照仅供观看。安装包不含视频。

## 从几张照片开始

把照片放在一起，打开能读图和运行本地命令的 Codex，试着这样说。

> 用 $afterlight-film 看这组照片，先检查我的电脑，再根据照片里的细节写一个只属于它们的故事。做一段约 20 秒的短片，挑一个最值得重建的镜头先试拍。没有资料的日期和人物关系不要猜。原件保留，暂时不加音乐。

假如照片是一扇挂着雨珠的窗、一双刚进门的鞋和放晴后的街道，可以从水迹找到转场。如果换成宠物与搬家的纸箱，主角、场景、动作和落点都应该跟着换。制作时无需照搬参考片的地点、形象、月份或片长，也不需要先替工具写剧本。

| 你给的线索 | 制作时怎样处理 | 你能看到什么 |
| --- | --- | --- |
| 原图和少量说明 | 查重复、读方向、核日期、看每张图，区分照片事实和拟拍动作 | 联系表、按图编写的剧本、网页分镜 |
| 重要场景或人物 | 先定比例、视线和光向，再做几何、材质、表演和接触 | 独立 Blender 镜头、测试帧和预算 |
| 指出的违和细节 | 测接触、肘部朝向、脚底漂移、材质和重叠几何，单独重做受影响的镜头 | 修后帧、检查记录与对应时间码 |
| 想保留的节奏 | 锁定切点，按镜头分配整数帧，合并同页照片 | MP4、可编辑的 Blender 时间线、离线看片页 |

**效果边界**　Codex 负责逐图理解、编剧和针对照片的场景创作。配套程序负责整理、排时、搭建、试渲染和复核。单跑命令行只能先得到粗排。参考片中的真人比例角色、建筑和表演经历了多轮专门建模与修订。安装包没有现成人脸、绑定或该片资产，不能保证凭一张照片自动还原不可见的细节。

## 安装

1. [下载独立 ZIP](https://github.com/BruteForceAesthetics/afterlight-film/releases/download/v1.0.0/afterlight-film-v1.0.0.zip) 并解压。把包含 `SKILL.md` 的 `afterlight-film` 文件夹放到当前项目的 `.agents/skills/`，或用户目录的 `.agents/skills/`。不要套两层同名文件夹。也可直接从仓库复制 `skills/afterlight-film`。参考 [Codex 的 Skill 发现规则](https://developers.openai.com/codex/skills/)。
2. 打开相应项目，输入 `$afterlight-film`。若未出现，重新打开 Codex 会话。无需安装其他作者的 Skill、云端渲染服务或独立的模型 API。
3. 硬件预检只需要 Python 3.11+。读图使用 Pillow 10.1+，HEIC/HEIF 可选 pillow-heif。预剪和合片需要有 libx264 的 FFmpeg 与 ffprobe。三维制作需要 Blender 4.3+，本次 Windows 实测为 5.3.1。优先使用已有软件和独立 Python 环境。
4. 只想跑预检，可以从仓库根目录执行下面的命令。把工作路径换成一个新的本地目录，和原图、仓库分开。脚本不改全局设置。

```sh
python skills/afterlight-film/scripts/afterlight.py doctor -w "../my-film-work"
```

## 轻薄本怎么用

预检会报告电源状态、逻辑线程、总内存与可用内存、工作盘余量以及可确认的独显显存。查看结果后再定档。没有 Blender 仍可整理照片、写剧本和做轻量预剪。正在用电池、供电不明或资源太少时，内置工具不启动 Blender。统一内存、核显和未验证 GPU 不计为独立显存。

正式渲染前先测本镜头，按耗时估算剩余成本。传入的档位只能降低硬件上限，单次运行另有时间限制。多批完成的帧可以续用。资源监测有间隔，仍要留意温度和机器的实际响应。

## 选一段深入看

[电脑配置和渲染预算](skills/afterlight-film/references/capacity.md) · [按图编剧](skills/afterlight-film/references/story.md) · [模型与灯光](skills/afterlight-film/references/modeling.md) · [人物表演和接触](skills/afterlight-film/references/performance.md) · [剪辑与复核](skills/afterlight-film/references/edit.md) · [发布前检查](skills/afterlight-film/references/rights.md)

```sh
python -m unittest discover -s tests -v
```

测试默认使用临时目录及合成色块，不需要私人照片。真实 Blender 集成测试默认跳过。确认接电且资源充足后，设置当前进程环境变量 `AF_TEST_BLENDER=1` 可验证场景构建、动作写入、故意反向的肘部、错误反光与重叠网格检测。没有 FFmpeg 时音视频测试也会跳过。

## 使用权限

[个人非商业许可](LICENSE) 允许个人在本地使用、修改和备份工具，禁止转售和再分发。请分享原仓库链接。GitHub 平台内按其服务条款允许的操作不受影响。参考影片和剧照不随工具授权。详见 [制作来源和授权边界](docs/sources.md)。

工具本身不上传照片。使用多模态助手时请了解所选服务如何处理你主动提交的内容。不要把含原片、授权记录、私人文件名、照片副本和日志的工作目录发到公开仓库。
