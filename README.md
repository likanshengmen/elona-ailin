# 艾琳军师 + 艾琳桌宠

> ElonaPlus 2.30 汉化版的陪玩助手：一个能读游戏状态、陪你聊天、查地图查物品的「AI 军师」，
> 外加一个 Live2D 桌面宠物「艾琳」。Windows 64 位。

本项目是**传播版成品包**的源码仓库。仓库只收录源码与美术素材，可直接运行的完整包请到
[Releases](../../releases) 页面下载 zip，解压即用，无需安装 Python。

## 仓库里有什么

```
艾琳军师桌宠-传播版/
├─ 启动艾琳军师.exe         # 军师启动器（4 KB，调用内置 Python）
├─ 启动艾琳桌宠.exe         # 桌宠启动器
├─ 使用说明.txt             # 面向使用者的完整说明（先读这个）
├─ 模型导入说明.txt         # Live2D 模型导入三步法
├─ requirements.txt         # 军师运行时依赖
├─ AI军师/                  # ★ 核心源码与素材
│  ├─ 程序/                 # 62 个 Python 模块（军师、HUD、记忆、Live2D 联动等）
│  ├─ 素材/                 # 表情差分、界面、世界地图、像素图、衣物图标
│  ├─ 配置/                 # advisor_config.json（LLM 服务商）、hud_rules.json
│  ├─ 数据/                 # 世界地图.json
│  └─ 语音预录/             # 预录音效与 manifest
└─ 艾琳桌宠/                # 仅保留说明与启动脚本；Electron 运行时见 Releases
```

以下内容**不在仓库内**，属于忽略项：

| 忽略内容 | 原因 |
|---|---|
| `艾琳桌宠/` 的 Electron 运行时（`ailin-pet.exe` 195 MB 等） | 编译产物，319 MB，用 Releases 分发 |
| `运行环境/`（便携版 Python 3.12.14） | 3003 个文件、99.5 MB，可依 `requirements.txt` 重建 |
| `艾琳桌宠/models/`、`data/` | Live2D 模型版权归原作者；`data/` 是使用者本机数据 |
| `__pycache__/`、`*.pyc` | Python 字节码缓存 |
| `AI军师/runtime/`、`记忆/`、`*.log` | 使用者本机运行数据 |

## 从源码运行（不使用 Releases 成品包）

1. 安装 64 位 Python 3.12。
2. 建虚拟环境并装依赖：

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

3. 把整个文件夹放进 ElonaPlus 2.30 游戏根目录（与 `elonaplus_free.exe` 同层），
   然后运行 `AI军师\程序\elona_advisor.pyw`。
4. 想用 HUD：`AI军师\启动艾琳HUD.bat`。

## 配置 AI 回答能力

军师**不预设任何 API Key**。打开设置二选一：

- **云端 API**：填自己的 Key、模型名、接口地址（默认内置 DeepSeek 的 `deepseek-chat` 端点）。
- **本机 Ollama**：装好 Ollama 后 `ollama pull qwen2.5:7b`，军师默认连 `http://127.0.0.1:11434`。

`AI军师/配置/advisor_config.json` 里的 `api_key` 字段请保持为空再提交，密钥一律由使用者在设置界面填写。

## 素材与版权

- 桌宠默认 Live2D 模型（大肥鱼 / Deepseek 小鲸鱼）来自作者
  [B 站视频](https://www.bilibili.com/video/BV1KmxY66EZ3) 的免费分享，**本仓库不转发模型文件本身**，
  版权归原作者，下载与使用请遵守作者说明。
- 军师界面、表情差分、地图等美术素材为本包自带内容。
- 本项目不含 Elona 游戏本体，请自备可正常运行的正版游戏。

## 免责

软件按「现状」提供，游戏内存读取、OCR 与 AI 生成内容都可能出错，请以游戏内信息为准。
