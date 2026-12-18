# 核查：锦鲤同学帖子的 11 个 GitHub 项目（2026-12-18）

来源帖：https://x.com/loi_jinli/status/2133502475072049570
结论：11 个项目全部真实存在、近期活跃，10 个 MIT、1 个无 license。装 3 个，弃 8 个。未运行任何外部安装器，未 pip install。

## 装上的 3 个（适配改写 + 实测）

| 项目 | 仓库 | 适配技能 | 验证 |
|---|---|---|---|
| x-post-reader（311★ MIT） | escape9th/x-post-reader | x_post_reader（合并回退阶梯思路，脚本自行实现，固定主机白名单、GET-only、无凭据） | 实测读指定帖全文+引用帖+评论区成功 |
| muse-video-prompt-skill（900★ MIT） | masonmosen/muse-video-prompt-skill | muse_video_prompt（去掉作者个人默认，加入圆弧转场与慢节奏经验） | 抽帧脚本对《甘南》v2 实测成功 |
| muse-active-learning（457★ MIT） | shuo4476-ship-it/muse-active-learning | active_learning（与内置记忆去重，方法库放本地 notes） | 本次核查即按其方法执行 |

## 没装的 8 个

| 项目 | 理由 |
|---|---|
| muse-xkit（504★） | 含 Tor 轮换、PoW 挑战求解、keyless 免 Key 调用等绕限制手段，脚本审查成本高，已装方案够用 |
| muse-tan（571★） | 个人主目录镜像，X 阅读与已装重复，连接器形态更重 |
| fxtwitter-post-reader（8★） | 无 license，功能被覆盖，仅借鉴回退思路 |
| muse-grok-x-search（728★） | 硬依赖 Grok Build CLI + SuperGrok/X Premium 订阅或 API Key |
| x-reader（1023★） | uvx+Playwright+yt-dlp 重型链，小红书可能需登录，无刚需 |
| Agent Reach（121,778★） | 多平台需登录态，会复制 Chrome 登录会话，风险与用途不成比例 |
| muse-skill-manager（48★） | 技能数量少，盘点面板价值低 |
| awesome-muse-skills（521★） | 只作索引参考；帖子称 2648 个技能，仓库自述 2560，数字对不上 |
