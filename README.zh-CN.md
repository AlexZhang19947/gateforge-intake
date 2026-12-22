<h1 align="center">GateForge Intake</h1>

<p align="center">
  <a href="https://github.com/AlexZhang19947/gateforge-intake/actions/workflows/ci.yml"><img src="https://github.com/AlexZhang19947/gateforge-intake/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <img src="https://img.shields.io/badge/python-%3E%3D3.10-3776AB?style=flat&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/runtime%20deps-0-10B981?style=flat" alt="零运行时依赖" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-08C?style=flat" alt="License: MIT" /></a>
</p>

<p align="center">
  <strong><a href="https://github.com/AlexZhang19947/gateforge">GateForge</a> 官方外挂反馈接入与触发器</strong> —— 全自动只读 Issue 侦察 + 维护者标签授权触发交付，严格隔离不可信外部输入。
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="https://github.com/AlexZhang19947/gateforge">GateForge Core</a> ·
  <a href="#快速上手">快速上手</a>
</p>

---

## 为什么做成独立外挂？

公开 GitHub Issue 和团队反馈频道天然属于**不可信外部输入**，绝不能让外部文本直接触发改代码或开 PR。

`gateforge-intake` 独立于 [GateForge Core](https://github.com/AlexZhang19947/gateforge)，是一个零第三方依赖、无状态的定时轮询 CLI（默认每 30 分钟运行一次，可直接复用本机订阅额度），强制执行**两阶段安全闸门**：

1. **阶段 1（全自动只读侦察）**：拉取新 Issue → 跳过噪声与 Bot 自身事件 → 将标题/正文转义并封装进 `<untrusted_issue_data>` 防注入数据块 → 只读定位疑似根因与影响范围 → 发一条带 `<!-- gateforge-intake -->` 幂等标记的侦察评论；**绝不改代码、绝不开 PR**。
2. **阶段 2（维护者标签授权交付）**：通过 GitHub Issue Events 核验贴上 `gateforge:approved` 的操作者属于 `trusted_maintainers` 白名单且非 Bot 账号 → 仅触发一次 `gateforge run`，全过程受 GateForge 硬门禁保护。

### 核心护栏
- **防重入单实例锁 + 批处理上限**：SQLite 单调时钟 TTL 锁防止 30 分钟定时任务重叠，`max_issues_per_poll`（默认 `3`）防止额度突发耗尽；
- **噪声 Issue 零模型成本拦截**：极短/空白 Issue 直接礼貌模板引导补充复现步骤；
- **全外置零硬编码配置**：每个项目一份 `~/.config/gateforge-intake/projects/<project>.json`（`0600`），仓库零私有频道 ID 或业务硬编码。

---

## 快速上手（macOS / Linux / Windows）

```bash
git clone https://github.com/AlexZhang19947/gateforge-intake.git
cd gateforge-intake
pip install -e .

# macOS / Linux（Windows 下复制到 %USERPROFILE%\.config\gateforge-intake\projects\my-app.json，无需 chmod）
mkdir -p ~/.config/gateforge-intake/projects
cp configs.example/project.example.json ~/.config/gateforge-intake/projects/my-app.json
chmod 600 ~/.config/gateforge-intake/projects/my-app.json

gateforge-intake doctor --project my-app
gateforge-intake poll --project my-app --dry-run
```

## 生态关联
- **核心确定性交付控制面**：[AlexZhang19947/gateforge](https://github.com/AlexZhang19947/gateforge)

## 开源协议
[MIT](LICENSE)
