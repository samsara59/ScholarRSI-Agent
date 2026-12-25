# ScholarRSI 个人科研工作台

在同一个「项目与论文」入口管理项目、博士论文、会议论文和期刊论文。可单独写一篇论文，也可以将它关联到多个项目。写作、审稿和总结经验共用本机 SQLite 资料库。

## 启动

建议使用 Python 3.11，在项目根目录创建独立环境。以下命令适用于 Windows PowerShell。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B main.py --temporary
```

首次体验时使用临时空库，退出后自动清除。要保存写作记录，请去掉 `--temporary` 参数。

默认打开本机浏览器，服务只监听 `127.0.0.1` 的随机端口。保持终端打开，按 Ctrl+C 退出。`--no-browser` 只打印地址。PDF 解析使用 PyMuPDF。

[设计说明](design/scholarrsi-v4/产品设计.md)中的[离线演示](design/scholarrsi-v4/index.html)使用样例和模拟回复。正式程序通过 `main.py` 启动，复用设计目录里的样式、图标和界面组件。

## 日常操作

- **继续写作**　首页回到上次保存的章节。修改先预览，采纳后产生新版本。可从历史恢复为新版，或导出 Markdown。
- **组织成果**　在项目中管理关联，在博士论文的「研究主线」为章节选取来源论文。关联可解除，稿件保留。会议和期刊稿件分别提供投稿检查。
- **文献与实验**　导入文献后选取段落核对证据。打开选题，点击「转为实验方案」，补充假设、数据划分、实验对照与评价指标。方案和实际结果分开记录，方案可回到来源选题。不会自动运行实验。
- **审稿与回复**　从论文页进入「审稿与回复」或「返修与回复」。可记录人工意见，也可从有文字批注的 PDF、DOCX 提取意见，逐条核实版本与章节。原件请自行保留。可以记录评审人、轮次、编辑决定及回复，正文更新后需要重新核对。
- **主公式与创新**　打开论文，在同名页签记录研究问题、主公式和比较基线。每个修改的算子或约束分别填写引言缺口、方法变化、证明前提、实验对照和已有证据。可预览当前章节请求并从答复提取可编辑提纲。保存提纲不会改写论文。
- **单篇复盘**　在「跨论文经验 → 整篇复盘」查看同一稿件不同版本的意见与后续修改，保存本机笔记。也可以按主题勾选意见，查看两版正文、手动定位未匹配的引文，或预览 Codex 分类与单篇复盘请求。
- **本稿自查**　从「整篇复盘」选择「提炼本稿自查项」，预览单稿的编号意见和有限摘录。最多 200 条意见，仍受请求长度限制。结果仅随笔记保存，核查需要选定章节，判断按稿件版本另存。自动检查可以提示图注与正文的图形描述不一致、分段公式端点重叠。仅能识别部分文本格式，仍需查看原图或代码。
- **自动进化**　本机按九种常见问题建议主题，支持自定义。文档批注须先核实，再确认分类。同一项目或独立稿件区内，两项不同研究出现同一已确认主题且材料有区别时，生成待确认的检查项。确认并指定稿件后，才会在该稿中显示提醒。可暂停、重新开启、点击「重新扫描」，或运行 `python scripts/run_autonomous_scheduler.py` 单次扫描。
- **验证与修订**　用「核查本节」预览检查请求。核对后登记命中、误报或遗漏。误报和遗漏会暂停该稿上的提醒，开启自动进化时还会给出修订建议。确认新版后需重新选择稿件和验证。旧版记录可回看，也能据此起草修订。
- **主动总结**　点击「选取多篇材料」，分别从个人修订或外部范文中选择独立研究的段落。优先使用原始研究标识。没有标识时，同一研究的不同稿件请在「稿件设置」填写相同研究名。题名归一化和文段去重无法识别所有同源材料。

## 如何使用 Codex 和技能

需要能在当前终端运行并已登录的 Codex CLI。也可设置 `SCHOLARRSI_CODEX` 指向可执行文件。点击科研助手里的按钮会先预览所选技能与材料，点击「确认调用」才会使用账户额度并发送请求。只在审核后发送允许提供给模型的材料。未登录时仍可手工写作、保存和查阅资料。

已内置[主公式写作](skills/formula-led-writing/SKILL.md)、[博士论文](skills/dissertation-synthesis/SKILL.md)、[会议论文](skills/conference-paper/SKILL.md)、[期刊论文](skills/journal-paper/SKILL.md)、[文献选题](skills/idea-literature-mining/SKILL.md)与[跨论文总结](skills/cross-paper-lessons/SKILL.md)。将可信技能放入 `skills/<目录>/SKILL.md` 后在技能库重新扫描，可查看全文和停用。当前读取 YAML 头中单行的 `name` 和 `description`，名称用小写字母、数字及连字符，不能重复。仅加载所选说明正文，不自动执行技能配套脚本或加载附件。

[CCFA-Skills](https://github.com/mikubaka88/CCFA-Skills) 和 [P-Accept](https://github.com/mikutyan4/P-Accept) 可按需选择兼容的说明文件，本项目未捆绑这两个仓库。调用通过 [Codex 非交互模式](https://developers.openai.com/codex/noninteractive/) 注入说明，技能目录结构参见 [Codex Skills](https://developers.openai.com/codex/skills/)。

## 数据和备份

首次正常启动会在 `data/core/scholar_rsi.sqlite3` 创建资料库。旧版分离安装也可读取 `ScholarRSI-Data/data/core/scholar_rsi.sqlite3`。项目默认忽略这两个资料目录和常见的论文、数据库、密钥与备份文件。请另行备份本地资料，推送前检查暂存内容。技能说明和测试代码里只使用虚构示例。

## 运行测试

在项目根目录打开 PowerShell。

```powershell
$env:PYTHONPATH = "src;scripts;tests;."
.\.venv\Scripts\python.exe -X utf8 -B -m unittest discover -s tests
```

浏览器交互测试另需 Node.js 和 Playwright。安装后运行 `tools/smoke_workbench.py`，可将 Chromium 系浏览器的可执行文件路径作为第一个参数传入。脚本会使用临时库和离线模拟回复。
