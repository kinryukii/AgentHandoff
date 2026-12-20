# AgentHandoff

[English](README.md) · **简体中文** · [日本語](README.ja.md)

**切换开发助手，接着上次的工作。** 今天用 Claude Code，明天换 Codex。AgentHandoff 把最近的开发记录、原文链接和交接备注整理成一份本地 Markdown 项目记忆。

[下载 Windows 版](https://github.com/kinryukii/AgentHandoff/releases) · v0.1.0 Beta · [MIT 许可](LICENSE)

![AgentHandoff 中文主界面，显示项目和已连接的开发助手](docs/screenshots/home-zh.png)

## 第一次交接

1. 点击「添加项目」，选择开发助手实际使用的工作目录。
2. 在「项目设置」中选择数据源，决定是否包含 Git 信息和进度消息。写下交接备注，例如“解析器测试已通过，接下来请检查空输入的情况”。
3. 点击「立即同步」。这一步只更新本地副本。打开「项目记忆」检查 Markdown 文件。
4. 点击「生成交接」，选择下一位助手并预览交接指令。复制后，确保新助手有权读取该目录。粘贴路径本身不会授予访问权限。

需要跨设备使用时，先登录 Google Drive 桌面版。点击「选择云盘目录」，绑定本人账户的「我的云端硬盘」根目录。进入「预览并发送」，核对文件后点击「写入 Drive」。等桌面客户端完成上传后，在另一台设备上打开 `AgentHandoff/PROJECT_INDEX.md`，沿项目链接进入 `START_HERE.md`。

## 项目记忆的来源

| 来源 | 收录方式 |
| --- | --- |
| Codex、Claude Code | 按项目工作目录匹配支持的本地会话格式。 |
| 其他助手 | 通过「导入文件」添加 Markdown、JSON 或 JSONL。Markdown 报告通过「添加报告」单独选择。 |
| 开发记录 | 根据 `决策：`、`失败：`、`待办：` 等明确标记整理摘录。可沿链接查看后续纠正。 |

导入 JSONL 时，每行放一条可见发言。时间统一显示为 UTC。缺少时间戳时采用文件修改时间。

```json
{"role":"user","content":"要求：支持空输入。","timestamp":"2025-04-12T09:30:00Z"}
```

## 隐私与保留

无需调用模型 API。自动过滤可能遗漏敏感信息，也可能误删有用内容。发送前请检查预览、云盘账户和目录权限。历史对话只供查证，继续工作前请核对实际分支、文件和测试状态。

Windows 本地数据保存在 `%LOCALAPPDATA%\AgentHandoff`。更改筛选条件可能重建索引，旧的本地文件和云端快照仍可能保留。请自行核对并清理不再需要的副本。

## 从源码启动

在仓库根目录激活 Python 3.11 或更高版本的虚拟环境后运行

```sh
python -m pip install .
python -m agenthandoff
```
