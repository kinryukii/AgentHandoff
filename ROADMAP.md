# AgentHandoff roadmap

[English](#en) · [简体中文](#zh-cn) · [日本語](#ja) · [Changelog](CHANGELOG.md)

<a id="en"></a>

## Automatic recognition and management

**Planned. Development has not started.** No target version or release date has been set.

When a project moves or a user works in several folders, it can be hard to tell which records belong together. The proposal is to help users review those records before deciding what to keep.

- Suggest a project for each record and show the evidence for the match. Flag ambiguous records for review.
- Suggest which sessions to archive locally and which reviewed handoffs to back up. Show the storage impact and let the user correct or dismiss suggestions.
- Keep private originals separate from filtered handoffs. A suggested match would never authorize an upload or deletion.

Today, AgentHandoff matches configured working directories and offers search, scheduled checks and opt-in compression. These existing rules do not make cross-project recommendations.

<a id="zh-cn"></a>

## 自动识别与管理

**计划中，尚未开始开发。** 暂未确定目标版本或发布时间。

同一个项目换过目录，或长期在多个目录中开发时，用户往往需要逐条判断哪些记录属于同一个项目。计划探索以下做法。

- **识别归属。** 为记录建议所属项目，展示判断依据。多个项目都可能匹配时，交给用户确认。
- **提供管理建议。** 提示哪些会话适合本地归档、哪些已审核的交接值得备份，展示预计空间占用，允许用户纠正或忽略建议。
- **保留隐私边界。** 原始会话与过滤后的交接资料继续分开。识别结果本身不授权上传或删除。

现有版本已经支持按配置的工作目录匹配会话、检索记录、定时检查和可选压缩。跨项目识别与管理建议仍属后续计划。

<a id="ja"></a>

## 自動識別と管理

**計画段階で、開発は未着手です。** 対象バージョンと公開時期は未定です。

フォルダーを移動した場合や、複数の場所で作業する場合に、どの記録が同じプロジェクトに属するかを判断しやすくするため、次の案を検討しています。

- 記録の所属先と判断の根拠を示し、候補が複数ある場合は利用者の確認に回す。
- ローカルに保存する会話と、バックアップする確認済みの引き継ぎを提案する。容量の目安を示し、提案を修正したり見送ったりできるようにする。
- 原文とフィルター済みの引き継ぎを分けて扱う。識別結果だけでアップロードや削除を許可しない。

現行版には設定した作業フォルダーとの照合、検索、定期確認、任意の圧縮があります。プロジェクトをまたいだ識別と管理の提案は今後の計画です。
