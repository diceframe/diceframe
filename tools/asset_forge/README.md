# DiceFrame Worlds 离线 AI 资产工厂 (`tools/asset_forge`)

用于把 AI 生成的 2D 游戏素材（支持奇幻 `mistbrook` 与国风武侠 `qingyun`，支持 `handpainted` 手绘 2.5D 与 `pixel` 像素双模式）批量抠图、去绿边溢色、锁死底部脚底基线（防游戏内脚滑）并输出标准美术包清单到 `frontend-v2/public/town-assets/<theme>/manifest.json`。

**普通玩家零生图 API 依赖**：只需维护者或创作者离线运行一次打包，客户端进入小镇时自动热加载对应主题的 AI 资产包，未提供资产包时自动无缝回退内置程序纹理。

## 用法

```bash
# 1. 导出国风青云镇（或奇幻晨雾镇）的完整标准槽位生图 Prompt 表
python tools/asset_forge/forge.py plan --theme qingyun --style handpainted --out qingyun-prompts.json

# 2. 如果你用 ComfyUI / SpriteKiln / Midjourney 已经抽好原图放在 ./raw_qingyun/ 中，一键校准打包
python tools/asset_forge/forge.py calibrate --theme qingyun --style handpainted --input ./raw_qingyun

# 3. 或者直接接入 OpenAI 兼容生图 API 批量生成并校准打包
python tools/asset_forge/forge.py generate \
  --theme mistbrook \
  --style handpainted \
  --api-base https://your-provider/v1 \
  --api-key YOUR_KEY \
  --model gpt-image-1
```

打包后重新运行 `npm run build`（或直接放在 `static-v2/town-assets/<theme>/`），游戏内自动切换为精绘 AI 美术资产。
