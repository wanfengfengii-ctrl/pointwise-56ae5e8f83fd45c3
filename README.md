# 青汀社区读剧台

编稿员交来正文、共用导赏和领读分工。发行员根据校样签出正式稿。领读员逐段领读，在调用处进入导赏，在场景边界交棒。下一班拿场册核对受众实际听到的顺序、文字和出处。服务只在本机环回地址监听，依赖 Python 3.11 标准库和 SQLite。

```sh
python3 -B -m floor.http serve --db reading.sqlite3 --port 8765
python3 -B -m floor.http demo
python3 -B check_project.py
```

最后一条是控制台物化时提供的完整回归入口。项目源码也可独立用 `python3 -B -m unittest discover -s tests -t .` 运行原套件。演示在独立临时数据库中读入 `samples/riverside.json`，走校样、发行、开场、领播、返场、停读交棒和封册。正常启动只补建缺失的表。换进程使用同一个 `--db` 即读取原数据。该文件可留存正式稿、在办场、原执和场册。

## 稿件和校样

`POST /proof` 接收样稿所示 JSON 对象。`score`、`version` 为稳定的非空名称。`scenes` 中每个场景有 `id` 和非空 `segments`，场景按 `scene_order` 的显式次序串接。`talks` 是导赏名到有序段列表的对象，空列表表示进入后可直接返场。`cast` 将角色名映射到领读员名。`breaks` 将场景名映射到场前停读标识，空对象表示无停读点。

段有 `point` 和 `id`。点在正文内全局唯一，在每段导赏内各自唯一，段号在所属正文或导赏内唯一。段号可用整数或具名值，执行次序由输入顺序决定。普通段有 `role` 和 `text`，调用段有 `call`，其中 `id` 在同稿内唯一，`talk` 指向导赏，`role` 是返场及进入操作的角色，`return_text` 是本调用处的返场词，`return_to` 指向该调用所属层的接点。`return_to: null` 结束这一层。收尾与待领条目在接口上可区分。文本保留原字面。名称长度为 1 至 80 个可打印字符，首尾不能有空白。

校样验证已声明的起读点、调用目标、返回边及角色，给出 `proof`、`passed`、`steps`、`body_points` 和 `roles`。有错返回 422 及 `error`，其中引用和循环错误带 `position`。正文和导赏的同名局部点是不同位置。走读按进入、内层内容、返场、所属层后续的顺序展开，超过 20,000 步的走读退回校样。`GET /proof?score=river&version=V1` 读取原校样。重复提交同稿号、版次和内容会读取原结果，修改同版内容返回 409，请使用新版本。

## 发行与开场

- `POST /publish` 提交 `score`、`version`，以及可选 `session`。省略 `session` 表示通用发行，有专用发行的场优先读专用稿。返回 `issuance`、`score`、`version`、`session`、`proof`。重复签发同一范围和版次复领原发行号和原校样号。
- `GET /publish?score=river&session=evening` 查适用于该场的现行稿。省略 `session` 查通用稿。指定 `version` 可查历史原稿和校样，同时指定 `session` 时按专用发行范围查。
- `POST /open` 提交 `score`、`version`、`session`，使用适用于该场的正式版开场。成功返回 `kind: opened`、场号、版次、起读 `point` 和当场 `plan`。

读剧在办期间，现场编配保留开场时的场序、角色分工和按场景标记的停读点。适用的勘误保留场序，继续使用当场能领读的角色，并保留当场的待领和返回接点。发行端以同一事务读入在办需求并切换正式指针。候选稿缺少所需接点时返回 409 `continuation_conflict`，与固定编配不兼容时返回 409 `running_plan_conflict`。旧正式稿仍可领读。导赏当前正在播的下一段可按新稿读取。当次已约定的返场仍由实际进入时的稿版确定，返回位置则在现行正式稿上接续。

## 领读、查单与收场

- `POST /next` 提交 `session`、`request`、`role`。可能返回 `spoken`、`pause`、`call`、`talk_end` 或 `finished`。停读由下一待领角色领取，新号可从同一位置接续。到调用处可以用 `next` 看调用标识，或直接按已知标识进入。若该点有尚未提示的停读，须先用 `next` 领取停读提示。领读角色来自 `cast` 的键，实际领读员随实播返回。
- `POST /invoke` 提交 `session`、`request`、`role` 和 `action`。`action: enter` 时另带 `call`，成功为 `entered`，`invocation` 为本次获准进入的请求号，在场内唯一。`action: finish` 时另带该实际 `invocation`。导赏读到终点后才可结束栈顶；结束提交一次 `spoken` 返场。内层返场恢复其父层，最外层才回正文。
- `GET /receipt?session=evening&request=n1` 按同场原请求号查实际实播。`spoken` 有 `session`、`seq`、`role`、`reader`、`text`、`invocation` 和 `origin`。`invocation` 在正文实播时为 null。`origin` 记载当时的稿号、版次、发行号、文本种类、所在层、接点和段号。停读、进入、预览、完结、收场及未知请求没有实播原执，查询返回 404 `receipt_not_spoken`。
- `POST /close` 提交 `session`、`request`。正文经 `next` 确认为 `finished` 且无在办导赏才可封册，成功返回 `closed` 和固定 `book`、`entries`。提前收场返回 409，原进度保留。
- `GET /book?book=1` 返回场册，追加 `&seq=2` 可读一笔。场册按实际实播号排序，条目保留原实播字段，`origin.proof` 另指向核对过的原校样。未知场册和未知实播号返回 404。

同一场的 `next`、`invoke`、`close` 共用请求号空间。同号同参复领原操作结果，换参返回 409 `request_conflict`。失败操作保留进度和序号，业务成功提交后才发送应答。角色不符返回 409 `wrong_role`，调用位置或退出次序不符也返回带 `error.code` 的 409。错误请求格式返回 400 或 422。JSON 请求体上限为 1 MiB。
