# bidpro

**Zero-defect B2B tender system — an Agent Skill for strategy, print-grade documents, and on-time delivery.**

**零缺陷 B2B 投标系统 —— 面向策略、印刷级文档与准时交付的 Agent Skill。**

---

## English

### Positioning

Pricing is math. **Tendering is a high-stakes human-organization trust and compliance ritual**: a committee reads a physical binder under time pressure and judges both the offer and the organization behind it.

`bidpro` turns tendering from last-minute document assembly into a repeatable, strategy-driven, print-verified process. It combines:

1. **Strategic winning** — align bid architecture, pricing, technical proof and value-adds with the buyer's evaluation rubric, approval chain and competitor weaknesses.
2. **Zero-defect delivery** — a Day-0 human alignment gate, hard time gates, a single merge lock, automated preflight checks, four output modes (office simplex/duplex, print shop, electronic) and physical test prints.

It is a portable [Agent Skill](https://agentskills.io) (`SKILL.md` + `references/` + `scripts/`) that runs in **Grok Bot, Claude Code, OpenAI Codex and Google Gemini CLI**.

### Architecture

```mermaid
flowchart TD
    RFP[RFP received] --> M0[Step 0 · Day-0 Alignment Gate<br/>1-page brief within 2 h<br/>15-min owner sign-off]
    M0 --> A[Module A · Strategic Alignment<br/>evaluation & disqualification matrix<br/>stakeholder map · differentiation<br/>cost anchoring · tax cleanliness]
    A --> B[Module B · Document Architecture<br/>standalone pages · attachment scale<br/>4 output modes · binding gutters<br/>3-way consistency]
    B --> C[Module C · Delivery Pipeline<br/>T-48h finance lock → T-24h freeze<br/>T-12h preflight + test print<br/>T-4h merge lock → T-2.5h print lock]
    C --> P{14-gate preflight<br/>scripts/preflight_check.py}
    P -- hard failure --> B
    P -- clean --> S[Domain sign-offs → executive review → logistics → submission]
    S --> F[Retro & flywheel: reusable assets]
```

```text
RFP ─► [0] Day-0 Alignment ─► [A] Strategy ─► [B] Document Engineering ─► [C] Delivery Pipeline
              │                                                                │
              └─ 1-page brief + owner sign-off                 14-gate preflight ┘─► sign-off ─► submit
```

### Features

- **Module 0 — Day-0 alignment gate**: within 2 hours of receiving the RFP, a 1-page brief (disqualification redlines, evaluator/approval-chain map, backward physical timeline, first-time blind-spot flags) and a 15-minute owner sign-off before drafting.
- **Strategic alignment**: buyer evaluation & disqualification matrix, stakeholder map, competitor positioning, positive deviations.
- **Cost anchoring & negotiation chips**: prices tied to live inventory/ERP costs and OEM specs; no volunteered "free" promises — optional value-adds are held for clarification rounds.
- **Tax cleanliness**: pluggable country tax-authority lint packs in `references/tax-packs/`.
- **Document engineering**: standalone commitment pages with bottom-pinned signatures, true-scale attachments (A4 full-page vs ID 1:1), four output modes with binding-method gutters, landscape-aware attachments, freshness/validity checks, typography & volume-color discipline, historical corporate policy exception, cover-edge discipline.
- **Variable-injected templates**: `tender_date`, `client_name`, `tender_id` prevent stale dates and leftover client names.
- **Three-way consistency**: cover declaration = envelope text = USB folder tree, character-for-character; `internal_*` files are banned from the USB tree.
- **Image safety gate**: one shared forbidden-term list for text and charts, plus image metadata and optional OCR scanning.
- **Backward schedule & concurrency**: T-72h/Day-0, T-48h, T-24h, T-12h, T-4h single merge lock, T-2.5h hard print lock; compilation separated from delivery-day logistics; five domain sign-offs before executive review.
- **Automated preflight**: `scripts/preflight_check.py` writes JSON + Markdown reports and exits non-zero on hard failures.

### Repository layout

```text
bidpro/
├── SKILL.md
├── README.md
├── LICENSE
├── references/
│   ├── 01-bidding-strategy.md
│   ├── 02-document-architecture.md
│   ├── 03-preflight-checklist.md
│   ├── 04-delivery-timeline.md
│   └── tax-packs/
│       ├── README.md
│       ├── generic.md
│       └── example-jurisdiction.md
├── scripts/
│   ├── preflight_check.py
│   ├── build_tracks.py
│   ├── build_dual_track.py
│   └── install.sh
├── examples/
│   ├── sample_bid_manifest.yaml
│   ├── sample_bid_manifest.json
│   ├── sample_bid.html
│   ├── sample_envelope.txt
│   ├── shared_forbidden_terms.txt
│   └── sample_usb/
└── .github/
    ├── ISSUE_TEMPLATE/
    │   ├── bug_report.md
    │   └── feature_request.md
    └── PULL_REQUEST_TEMPLATE.md
```

### Quickstart

Requirements: Python 3.9+ (standard library only). Optional: `pdftotext`, `pdfinfo`, `pdfimages` (Poppler) for PDF input, and `tesseract` for OCR of embedded images. PyYAML is used if installed; otherwise a built-in YAML subset parser reads the manifest.

```bash
git clone https://github.com/james007zhu-tech/bidpro.git
cd bidpro

# 1. Run the preflight on the anonymized sample (expected: PASS, exit 0)
python3 scripts/preflight_check.py --manifest examples/sample_bid_manifest.yaml --report-dir /tmp/preflight

# 2. Build the four output modes
python3 scripts/build_tracks.py examples/sample_bid.html --mode all --out-dir /tmp/tracks \
  --paging-seal "ACME INDUSTRIAL SERVICES"
```

For your own tender, copy `examples/sample_bid_manifest.yaml`, point `inputs` at your HTML/PDF, USB folder and envelope text, and adapt forbidden terms, tax pack, dates and sign-offs.

### Installation

```bash
# Claude Code, OpenAI Codex and Google Gemini CLI at once (symlinks)
bash scripts/install.sh --all

# Individual runtimes
bash scripts/install.sh --claude     # -> ~/.claude/skills/bidpro
bash scripts/install.sh --codex      # -> ~/.agents/skills/bidpro
bash scripts/install.sh --gemini     # -> ~/.gemini/skills/bidpro

# Copy instead of symlink, preview, or remove
bash scripts/install.sh --all --copy
bash scripts/install.sh --all --dry-run
bash scripts/install.sh --all --uninstall
```

Manual installation:

```bash
# Claude Code
mkdir -p ~/.claude/skills && cp -R bidpro ~/.claude/skills/

# OpenAI Codex
mkdir -p ~/.agents/skills && cp -R bidpro ~/.agents/skills/

# Google Gemini CLI
mkdir -p ~/.gemini/skills && cp -R bidpro ~/.gemini/skills/
```

**Grok Bot**: add the `bidpro` folder as a skill in your Grok Bot skill settings (or copy it into the skills directory your Grok Bot workspace uses). The skill uses no runtime-specific tools.

For cloud agents, commit the folder into the repository's skills directory (for example `.claude/skills/` or `.agents/skills/`).

### Preflight gates

| Gate | Check |
|---|---|
| M0 | Day-0 kickoff brief and owner sign-off |
| S | Domain sign-offs: Finance/Tax, Technical/Cost, Visual/Print, Scope/USB/Sync, Final QA |
| F | T-48h finance lock, cost anchoring, no volunteered free promises |
| 1 | Forbidden jargon, nicknames, deprecated URLs, phones — text, filenames, image metadata, OCR |
| 2 | TOC-to-page consistency |
| 3 | Sequential heading numbering |
| 4 | Header/signature dates, historical policy dates, template variable drift |
| 5 | Tax & regulatory terminology (manifest rules + country pack) |
| 6 | Cover / envelope / USB three-way match + `internal_*` ban |
| 7 | Standalone pages, signature bottom-pinning, Original-vs-Copy stamp parity |
| 8 | Attachment scale & landscape-original orientation |
| 9 | Sync hygiene: no ` (1)` conflict copies, no superseded leftovers |
| 10 | Output mode & binding method margins/gutters |
| 11 | Visual contact-sheet eye-check (attestation) |
| 12 | Physical Page-1 test print sign-off (attestation) |
| 13 | Document freshness, expiration, stale price-list baseline & deprecated values |
| 14 | Typography, color discipline, four-surface volume color sync & clean bottom-pinned signatures |

### Contributing

Issues and pull requests are welcome. Keep all examples anonymized: fictional organizations only, no real client data, prices, contacts or internal identifiers. See the templates in `.github/`.

### License

MIT — see [LICENSE](LICENSE).

---

## 简体中文

### 定位

报价是数学题，**投标则是一场高风险的组织信任与合规仪式**：评审委员会在时间压力下翻阅实体标书，同时评判方案与背后的组织。

`bidpro` 把投标从临时拼凑文件，变成可重复、以策略驱动、经过打印验证的流程，同时解决两件事：

1. **策略制胜**：让标书结构、报价、技术证明和增值选项对准采购方评分规则、审批链和竞争对手弱点。
2. **零缺陷交付**：Day-0 人工对齐门禁、硬性时间节点、单一合并锁、自动预检、打印版/电子版双轨输出和实体试打印。

它是可移植的 Agent Skill（`SKILL.md` + `references/` + `scripts/`），可在 **Grok Bot、Claude Code、OpenAI Codex、Google Gemini CLI** 中使用。

### 核心特性

- **模块 0 — Day-0 对齐门禁**：收到招标文件后 2 小时内产出 1 页启动对齐简报（废标红线、评审人与审批链画像、倒排的实体交付时间表、首次/能力盲点标记），经决策人 15 分钟对齐签字后才开始撰写。
- **策略对齐**：采购方评审与废标矩阵、利益相关方地图、竞争定位、正偏离。
- **成本锚定与谈判筹码**：价格严格绑定实时库存/ERP 成本与原厂规格；不主动承诺非必要的「免费」项目，可选增值服务留作澄清阶段的谈判筹码。
- **税务合规**：`references/tax-packs/` 提供可插拔的国家税务机关校验包。
- **文档工程**：承诺类文件独立成页、签章沉底；附件按真实比例（A4 原件满版 vs 证件 1:1）；四种出稿模式（办公室单面/双面、打印店、电子版）与装订留白；横版附件横排；证照有效期与价格基准日检查；字体与分册颜色规范；历史公司制度页例外；封面出血纪律。
- **变量注入模板**：用 `tender_date`、`client_name`、`tender_id` 防止日期漂移和残留旧客户名称。
- **三处一字不差**：封面声明 = 信封文字 = U 盘目录结构；U 盘中禁止出现 `internal_*` 文件。
- **图片安全门禁**：文字与图表共用一份禁用词配置，并扫描图片元数据，可选 OCR。
- **倒排时间表与并发协议**：T-72h/Day-0、T-48h、T-24h、T-12h、T-4h 单一合并锁、T-2.5h 硬打印锁；文件编制与交付日后勤分离；高层评审前完成五个专业签核。
- **自动预检**：`scripts/preflight_check.py` 输出 JSON 与 Markdown 报告，存在硬性失败时返回非零退出码。

### 快速开始

```bash
git clone https://github.com/james007zhu-tech/bidpro.git
cd bidpro
python3 scripts/preflight_check.py --manifest examples/sample_bid_manifest.yaml --report-dir /tmp/preflight
python3 scripts/build_tracks.py examples/sample_bid.html --mode all --out-dir /tmp/tracks
```

### 安装

```bash
bash scripts/install.sh --all        # Claude Code + Codex + Gemini
bash scripts/install.sh --claude     # ~/.claude/skills/bidpro
bash scripts/install.sh --codex      # ~/.agents/skills/bidpro
bash scripts/install.sh --gemini     # ~/.gemini/skills/bidpro
bash scripts/install.sh --all --uninstall
```

**Grok Bot**：在 Grok Bot 的技能设置中添加 `bidpro` 文件夹（或复制到你的 Grok Bot 工作区使用的技能目录）。

### 贡献与许可

欢迎提交 Issue 和 PR。所有示例必须脱敏：只使用虚构机构，不含真实客户数据、价格、联系方式或内部标识。许可证：MIT。
