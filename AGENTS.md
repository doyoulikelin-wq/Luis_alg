# 癸癸仓库维护

每次提交都在根 README.md 的「更改日志」最上方新增一条 `- YYYY-MM-DD · 内容`，写清改了什么和验证结果。一次提交用一条独立记录，保留旧记录。每次更新都推送 GitHub，核对当前分支远端提交与本地 HEAD 相同，不能以仅本地提交结束。

首次使用本工作区运行 `git config --local core.hooksPath .githooks`。本机需要 Python 3、Git、已登录的 GitHub CLI。普通 `git commit` 会检查日志并自动推送。主分支先将同一个提交推到临时检查分支，GitHub Actions 逐项检查通过后再快进 main。失败时本地提交仍保留，修复原因后用 `python3 .githooks/publish.py` 重试。不要强推或绕过检查。其他电脑也要启用钩子。

GitHub 的 main 要求同一提交通过 GitHub Actions 的 `README changelog` 和 `verify`。临时分支 `readme-check/**` 与 PR 都运行完整校验。分支后续推送会重新检查相对 main 的全部提交。网站或未装钩子的客户端可提交到独立分支，待检查通过后合入 main。

涉及服务端、LLM 测试或资料时，按 [服务核对](SERVER.md) 检查线上版本和资料关系。共享代码和资源在 `server/` 维护，修改后用 `python3 -B tools/check_modules.py --write` 生成离线副本。公开仓库只保留示例部署配置，真实主机、管理地址与部署路径留在私有运维目录。运行 `python3 -B verify.py` 校验服务、独立算法和索引。只提交代码、可公开的元数据和测试样例。禁止提交私有证据原文、数据库、会话、评注、密钥和登录文件。推送代码与部署分开执行。
