# Repo Sync 控制仓库

这个仓库承载了一套 GitHub Actions 工作流，用于把 GitHub 仓库自动镜像到 GitCode 和 Gitee。

它支持：

- 任何可以用 `owner/repo` 表示的公开 GitHub 仓库
- 配置了 `SOURCE_GITHUB_TOKEN` 且具备读取权限时，你自己的 GitHub 私有仓库
- 自动创建 GitCode 和 Gitee 目标仓库
- 基于 bare mirror 的分支与标签同步，并排除 GitHub 专有引用，例如 `refs/pull/*`
- 按仓库选择是否同步 Git LFS
- 可选的链接重写，GitCode 支持仓库文档与 Release 说明
- 同步最新 `N` 个 GitHub Releases，包括元数据和附件

## 文件说明

- `.github/workflows/repo-sync.yml`：工作流入口
- `config/repos.yaml`：持久化的仓库清单
- `scripts/repo_sync.py`：矩阵解析与同步引擎

## 必需 Secrets

- `GITEE_TOKEN`：具备建仓、推送、发布权限的个人访问令牌
- `GITCODE_TOKEN`：具备建仓、推送、发布权限的个人访问令牌
- `SOURCE_GITHUB_TOKEN`：可选；同步私有源仓库时必需，也建议配置以提升 GitHub API 配额

Actions 里的 `github.token` 仍然会用于访问公开 GitHub API，但它不能替代私有源仓库所需的 `SOURCE_GITHUB_TOKEN`。

## 配置结构

`config/repos.yaml` 用来保存同步清单：

```yaml
defaults:
  release_limit: 10
  max_parallel: 3

repos:
  - id: upstream-example
    source:
      full_name: owner/repo
      private: false
    lfs: false
    release_limit: 10
    targets:
      gitee:
        enabled: true
        namespace: your-gitee-namespace
        name: repo
        visibility: public
        rewrite_readme_links: false
        sync_releases: true
      gitcode:
        enabled: true
        namespace: your-gitcode-namespace
        name: repo
        visibility: public
        rewrite_readme_links: false
        sync_releases: true
```

说明：

- `source.full_name` 必须是 `owner/repo`
- `source.private: true` 需要提供 `SOURCE_GITHUB_TOKEN`
- `visibility` 只能是 `public` 或 `private`
- `lfs: true` 会启用 `git lfs fetch --all` 和 `git lfs push --all`
- `rewrite_readme_links: true` 会在目标默认分支提交文档链接修改。GitCode 处理已跟踪的 Markdown、reStructuredText、AsciiDoc 和 README，覆盖翻译与子目录文档。Gitee 处理根目录 README。
- `release_limit` 会覆盖该仓库的默认 release 同步数量

## 手动运行

工作流支持两种模式：

- `manifest`：读取 `config/repos.yaml`
- `adhoc`：传入一份临时 JSON 配置，仅执行一次

`adhoc` 模式示例：

```json
{
  "id": "manual-open-source",
  "source": {
    "full_name": "owner/repo",
    "private": false
  },
  "lfs": false,
  "targets": {
    "gitee": {
      "enabled": true,
      "namespace": "your-gitee-namespace",
      "name": "repo",
      "visibility": "public",
      "rewrite_readme_links": false,
      "sync_releases": true
    },
    "gitcode": {
      "enabled": true,
      "namespace": "your-gitcode-namespace",
      "name": "repo",
      "visibility": "public",
      "rewrite_readme_links": false,
      "sync_releases": true
    }
  }
}
```

## 运行行为

对每个清单项，工作流会：

1. 读取 GitHub 仓库元数据和近期 Releases
2. 如果目标仓库不存在，则自动创建
3. 按配置同步 Git LFS 对象
4. 同步分支和标签，删除已过期的远端分支与标签
5. 同步近期 Releases 与附件，按配置重写 GitCode Release 说明
6. 按配置重写文档链接，并在目标默认分支提交修改

每个矩阵任务都会把该仓库的执行摘要写入 GitHub Actions 的 step summary。

## 当前范围

- 支持同步分支、标签、Releases，以及可选的 LFS
- GitCode 重写同仓库的 HTTPS／SSH 克隆、文件、目录、raw、提交、比较、源码归档与 Release 链接。Release 附件按同步清单匹配版本与文件名。
- Issues、Pull Requests、Discussions、Wiki、Packages、Actions 产物、GitHub 上传的媒体和第三方仓库继续指向上游。安装脚本内部的网络请求由对应上游项目维护。
- GitCode Release 仅修改说明或其它元数据时，会原地更新。附件变化仍由平台已有的附件同步流程处理。
- GitCode 有时会在分支和内容 API 已正常的情况下，仓库概览页仍显示 `empty_repo=true`；当前工作流会把这个状态差异写进 job summary
