# V4.3 短时情绪后效美术

新增 `assets/pet/anim/social_idle_pleased_0..3.png` 和 `assets/pet/anim/social_idle_annoyed_0..3.png` 各四幅新绘透明 PNG，全部 480×540，脚中心 X215、鞋底 alpha64 边界 Y521；原画 `art_source/sheets/social_idle_pleased_atlas_v43.png`、`social_idle_annoyed_atlas_v43.png`，真实桌宠显示尺度浅深背景验收 `art_source/desktop_mood_contact_v43.png`。

- 愉悦：自然放松坐姿，双手在膝盖，暖笑、闭眼微笑、明亮抬眼及余韵，耳尾细微变化，不复用被摸头时的触摸反应。
- 轻微嫌弃：同坐姿，抱臂、侧目、轻微鼓脸和垂耳，短暂闭眼及稍恢复的嘴角，尾保持身侧，明确区别旧抱尾护卫动作；无伤心、夸张愤怒、惩罚或催促视觉符号。

两组使用内建 ImageGen 分别生成严格 2×2 真 alpha 透明图集，参考同一项目现有 `idle_0.png`、`sit_happy.png`、`social_guard_2.png` 的角色造型/表达，不照搬外部作品。每组统一比例（0.8589 / 0.8319）、保留原生 alpha 并去除远端透明噪点，8 幅完整图均经明暗对照目检，尺寸、角透明、有效主体连通性、鞋锚、逐文件复制 SHA256 验证通过。不动先前四组、旧素材或代码。

接入后需代码/实机验证：情绪后效实际连续播放专用帧而非锁住原动作尾帧；保持短暂自然持续和回稳，不错误切入读书、走路、正在进食/睡眠、明确活动与高优先互动；恰当中断后不重复播放过时情绪；安静、隐藏/退出无新增气泡或后台负担。
