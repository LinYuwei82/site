# xiaotu.online 的 Fenestra 桌面外壳

把本仓库的真实静态站点原样嵌入 Fenestra，验证 `app://` 资源协议、CSP 白名单、
404 回退与外链导航拦截。站点源文件不做修改，外壳也不再包含任何 URL/HTML 改写。

验证基于 Fenestra `d2e442e`（`D:\projects\fenestra` 工作区干净），未改动框架仓库。
该提交修复了 404 回退导航被误判为失败、并补齐 `NewWindowRequested` 拦截。

> **复跑基线已刷新（2026-12-05 夜，macOS 档）**：消息通道契约（fenestra #14）的金路＋两条变异
> 实测钉在 fenestra main `488eade6a58c7758c28ade5bdeaebb595b6f8a0e`，档位见「消息通道鉴别契约」节。
> 该轮构建直连共享主工作树（当时在途改动为 `tools/cli/**`、`scripts/**`、`tests/fuzz/**`、
> `CMakeLists.txt` 的 #12 fuzz 目标与 `docs/**`），`eb79b7e..488eade` 的差异只有
> `scripts/test_cli_release_exec.cmake` 与 `tools/cli/src/release_stages.cpp`，未触及
> `include/fns/kernel/webview.h`／`src/platform/**`／`src/kernel/ipc_bridge.cpp`，故消息通道面可追认。
> 上文 `d2e442e` 档（Windows 真鼠标外链拦截）仍是独立平台档，不随本轮 macOS 结论外推。

## 构建与运行

```powershell
$env:FENESTRA_ROOT = "D:\projects\fenestra"
cmake -S desktop -B desktop/build -G "Visual Studio 17 2022" -A x64
cmake --build desktop/build --config Release --target xiaotu_site

desktop\build\Release\xiaotu-site.exe            # 正常打开窗口
desktop\build\Release\xiaotu-site.exe --selftest # 自动采集并写出 selftest-report.json
desktop\build\Release\xiaotu-site.exe --click-probe # 等外部真实鼠标点击 target="_blank" 外链探针
```

构建期由 `fns embed` 把暂存后的站点文件生成 `assets.gen.cpp`，运行时通过
`config.asset_provider = make_embedded_assets()` 从内存加载，不随包附带资源目录。

外壳只做两件事：

```cpp
config.asset_provider = fns::gen::make_embedded_assets();
config.allowed_connect_origins = {"https://dl.xiaotu.online"};
```

目录式 URL、MIME、404 回退、外链拦截全部由框架处理。

## 验证结果

### 1. 目录式 URL

`app://localhost/xiaotu/` 直接导航成功，页面为“小兔进销存”，`location.href` 保持
`app://localhost/xiaotu/`（不会被改写），样式 171 条规则、脚本正常执行，导航链接仍是
原样的 `/xiaotu/`、`/download/`。`fetch('/xiaotu/')` 返回 `200 text/html`。

框架做了两层兜底：`asset_path_from_url` 把结尾 `/` 映射到 `index.html`，内存资源提供者
在精确路径未命中时再尝试 `<path>/index.html`，MIME 也按 HTML 推断。

### 2. 404 回退

`fetch('/no-such-page')` 返回 `404`、`Content-Type: text/html`，正文是站点自己的
`404.html`（“这个页面不存在”）。导航到 `app://localhost/no-such-page` 也能正常渲染
404 页面。

WebView2 对 HTTP 404 主文档导航的 `NavigationCompleted.IsSuccess` 仍是 `false`，
但 Fenestra `d2e442e` 在资源层记录了主文档的 404 回退 URI，并在导航完成时把这种
情况修正为成功。外壳不再需要特判：

- `--selftest` 输出 `phases=4 unexpected_failure=0 not_found_nav_failed=0`；
- `selftest-report.json` 里不再出现 `{"navFailed": ...}` 记录；
- 404 阶段页面自身仍能执行脚本并回传完整诊断（标题“页面不存在 · 小兔在线”）。

### 3. CSP 外链白名单

默认策略之外，`allowed_connect_origins` 只追加到 `connect-src`：

```text
connect-src 'self' https://dl.xiaotu.online
```

页面内 `fetch(..., {mode:'no-cors'})` 返回 `opaque`，且 CSP 违规列表里没有
`connect-src` 记录，说明白名单已放行。但普通 CORS fetch 仍然 `Failed to fetch`，
下载页 9 个 `[data-manifest]` 行全部落到 `fallback`。

原因在服务端不在 CSP：直接请求 `dl.xiaotu.online` 的清单地址时，响应没有
`Access-Control-Allow-Origin`；分别带 `Origin: null`（`app://` 页面的序列化来源）
与 `Origin: https://xiaotu.online` 探测也都没有。需要给 OSS 配置允许对应来源的 CORS
规则（或改用同源代理），否则站点在浏览器里同样无法校准版本。

### 4. 外链导航拦截

`should_open_in_system_browser` 的判定：

| URL | 交给系统浏览器 |
| --- | --- |
| `https://gitee.com/...`、`https://dl.xiaotu.online/...`、`https://beian.miit.gov.cn/` | 是 |
| `mailto:...` | 是 |
| `app://localhost/index.html` | 否 |
| `http://127.0.0.1:5173/` | 否 |
| `about:blank` | 否 |

外链导航拦截分两条路径：同页导航走 `NavigationStarting`，`target="_blank"` 走
`NewWindowRequested`。同页导航在上一轮已用真实鼠标验证，本轮策略未变；本轮重点复验
`target="_blank"`，探针改为 `target="_blank"` 指向 `https://example.com/`。

**同页导航（`NavigationStarting`）**：点击事件到达（`clicked=true`），导航被取消，
最终 `location.href` 仍停在应用内页面。被取消的导航仍会触发一次
`NavigationCompleted`，所以最终 URL 需要在页面内重新读取确认。

**`target="_blank"` 外链（`NewWindowRequested`）**：Fenestra `d2e442e` 新增了
`NewWindowRequested` 处理，按同一套 `url_policy` 判定——外链交给系统浏览器，
其余目标一律 `Handled=TRUE` 拦截。用真实鼠标点击后：

| 观测项 | 结果 |
| --- | --- |
| `clicked` | `true` |
| `secondNavigation` | `false`（主 WebView 未发生二次导航） |
| `stayedOnApp` / 最终 `href` | `true` / `app://localhost/index.html` |
| 应用进程可见窗口数 | 点击前 1，点击后 1，无新增窗口（未开弹窗） |
| 系统浏览器 | 点击前 Chrome 未运行，点击后出现新窗口 `Example Domain - Google Chrome` |

即点击 `target="_blank"` 外链后应用没有弹窗、也没有被顶掉页面，外链由系统默认浏览器
（Chrome）接管；测试结束后已关闭本次拉起的 Chrome 窗口，本机状态复原。

平台层只拦截 `IsUserInitiated` 为真的导航；宿主自己调用 `load_url` 的外链不会拦截。

## 仍存在的问题

1. **更新清单缺 CORS**：CSP 白名单已放行，但 `dl.xiaotu.online` 不返回
   `Access-Control-Allow-Origin`，`app://` 页面的 `Origin` 是 `null`，CORS 请求必然失败；
   需要在 OSS/网关侧配置 CORS，框架和外壳都补不了。
   **已解决（2026-12-02）**：bucket `xiaotu-update-sz`（oss-cn-shenzhen）的 CORS 规则补入
   `null` 来源（GET/HEAD，`ResponseVary=true`）。实测 `Origin: null` 回显
   `Access-Control-Allow-Origin: null`，浏览器来源正常回显，无 Origin 请求不带 CORS 头；
   下载页 9 个 `[data-manifest]` 版本校准恢复。
   **macOS 面复核（2026-12-05 夜，#15 §7 待核项落定）**：`app://` 页面在 WKWebView 里的序列化
   来源**不是** `null`——探针已把 `location.origin` 落进报告，四相位一律为
   `app://localhost`。用同一 bucket 复核：带 `Origin: null` 与
   `Origin: https://xiaotu.online` 都回显 `Access-Control-Allow-Origin`，带
   `Origin: app://localhost` **不返回任何 CORS 头**；对应页面侧
   `externalFetch='error: Load failed'`、`externalFetchNoCors='opaque'`、9 行
   `[data-manifest]` 全落 `fallback`。即上面那条「`Origin` 是 `null`」只在 Windows/浏览器面成立，
   macOS 面需在 OSS CORS 规则里追加 `app://localhost` 来源（或改用同源代理）才会恢复校准。
   外壳与框架都补不了服务端规则，属站点侧待办。
2. **宿主主动导航不拦截**：`IsUserInitiated=false` 的 `load_url` 外部地址不会被转交
   系统浏览器，属于有意行为，但应用需要注意。
3. **子页相对路径**：从 `/xiaotu/` 页面请求 `assets/css/site.css` 会解析成
   `/xiaotu/assets/css/site.css` 而 404；站点全部使用根绝对路径，真实页面不受影响。
4. **懒加载图片**：产品截图带 `loading="lazy"`，滚动前 `naturalWidth=0`，属正常行为。
5. **zstd 分平台**：Windows 本机未找到 zstd，`fns embed` 输出 `0 zstd / 21 raw`，资源全部原样
   存储；**macOS 档（2026-12-05 夜）＝`17 zstd / 4 raw`（21 资产）**，即压缩存储路径首次在真实
   站点上跑通——由四相位 `--selftest` 反证：`/assets/css/site.css` 回 `200 text/css` 且
   `cssRuleCount=171`、3 张图 `imagesLoaded=3`，压缩条目解压与 MIME 均正常。若目标构建环境缺
   zstd，`assets.gen.cpp:24847` 的 `#error` 守卫会在编译期直接拦下，不会静默 404。

> **台账指针（非证据，仅指针）**：本分支的后续处理已登记进 fenestra 仓库 issue——
> [#14](https://github.com/LinYuwei82/fenestra/issues/14)（消息通道命名空间与代际守卫、
> selftest 看门狗、click-probe 计时线程退出竞争）与
> [#15](https://github.com/LinYuwei82/fenestra/issues/15)（真实站点端到端证据归属、
> 在当前 fenestra HEAD 重跑刷新基线、Mote 装载路线迁移决策）。
> **探针归属裁定（fenestra #15 决策点 1＝b）**：探针留在本分支（`fenestra-desktop`），不搬进
> fenestra、不合 site main；复跑的触发集、平台分档与回帖产物格式见 fenestra
> `docs/catchup-app-shell-evidence.md` §4，README 基线段随每轮复跑回写。#15 决策点 3（Mote 装载
> 路线迁移）＝暂关，前提与重开条件见该文 §5。
> 本 README 的外链拦截／打包体积档基线仍是 fenestra `d2e442e`（Windows 真机），仅「消息通道鉴别
> 契约」节已刷新到 2026-12-05 夜钉住的 main HEAD；两档互不代替。

## 打包体积

| 项目 | 体积 |
| --- | --- |
| 参与打包的站点文件 | 21 个 / 623,716 字节 |
| 站点仓库原始文件 | 705,118 字节（含 LICENSE、README、tools/render_site.py，未打包） |
| 生成 `assets.gen.cpp` | 3,319,052 字节（十六进制字面量，仅构建期存在） |
| `xiaotu-site.exe` | 964,096 字节（资源约占 65%） |
| `WebView2Loader.dll` | 195,424 字节 |
| 发行目录合计 | 1,159,520 字节（1.11 MiB） |
| 发行 ZIP | 627,239 字节 |

## 自检输出

`--selftest` 依次加载首页、`/xiaotu/`、`/download/index.html`、`/no-such-page`，
把页面内采集的 JSON 写入运行目录下的 `selftest-report.json`：路径与 MIME、CSP 内容、
CSP 违规、内联脚本是否执行、清单行状态、404 回退结果，末尾的 `urlPolicy` 分类表，
以及一条 `{"summary":{...}}`（`phases`/`rejected`/`timedOut`/`unexpectedFailure`/
`notFoundNavFailed`）。

`--click-probe` 会在页面左上角注入一个 `target="_blank"` 外链探针，把坐标写入
`click-probe.json`；外部用真实鼠标点击后，把 `probeTarget`、`clicked`、
`secondNavigation`、`stayedOnApp`、`timedOut`、`rejected` 与最终 URL 写入 `click-report.json`。

退出码纪律（2026-12-05 起，见下节判据）：

| 模式 | 0 | 2 |
| --- | --- | --- |
| `--selftest` | 采满 4 阶段、无意外导航失败、未超时 | 阶段不满、看门狗超时或 `unexpectedFailure` |
| `--click-probe` | 真点击＋拿到最终地址＋未超时（`conclusive=true`） | 其余一切（旧版不确定态也回 0＝假绿，已收口） |

看门狗缺省：selftest 90s、click-probe 30s；复验时用 `FNS_PROBE_TIMEOUT_MS=<毫秒>` 缩短，
不必真等满（拔回执类判据靠它）。

## 消息通道鉴别契约（fenestra #14）

内核 `on_message` 是**无鉴别力的共享通道**：页面 `postMessage`、其他注入脚本都落进同一条流；
`eval_with_result` 在 Windows 上还走同一通道（fenestra
`src/platform/windows/win32_webview_eval.cpp:36-40` 发、`:45-52` 由平台层先吃掉，
`src/platform/windows/win32_webview.cpp:229-236` 转发剩余消息；macOS/Linux 用原生异步回调，不占通道）。
消息源鉴别是**宿主责任**——本外壳的口径：

- 回执一律带 `fns-probe:<seq>:<payload>` 前缀；`<seq>` 是**该阶段的预期序号**。
  selftest 用页面阶段号 0..3；click-probe 固定 `0=ready`、`1=clicked`、`2=final`。
- 宿主 `probe_message()` 只在「前缀命中＋序号等于预期」时推进状态机，否则计数 `rejected`
  并**原样丢弃**（不写进报告，避免污染 `phase`/`manifestRows` 取证面）。
- 序号位数上限 9 位：页内输入按攻击面处理，防超长数字串整型溢出。
- 页面侧发送按平台分支：Windows 走 `chrome.webview.postMessage`，
  macOS/Linux 走 `webkit.messageHandlers.fns.postMessage`（handler 注册见 fenestra
  `src/platform/macos/cocoa_webview.mm:31`、`src/platform/linux/x11_webview.cpp:17`）。判例＝只写
  `chrome.webview` 时，cocoa 分支一条回执都发不出，selftest 空转到看门狗，看起来像"页面没跑"。
- **本外壳不用内核 IPC**：`WebView::on_message` 每实例只有一个回调槽（四后端一律
  `message_cb_ = std::move(callback)`），而 `Runtime` 每窗口无条件建 `KernelIpcBridge` 并在构造函数里
  占住该槽（fenestra `src/kernel/runtime.cpp:326-333`、`src/kernel/ipc_bridge.cpp:50-52`）。外壳注册
  `on_message` 就是**有意顶掉内核 IPC**（探针不需要 `ipc_client`）；要两者兼得得自己按前缀分流转喂。
  该约束已写进 fenestra `docs/api.md`「消息通道鉴别与归属」条款。
- 两条超时路径都可停止：`Deadline` 析构＝`cancel()`＋`join()`，且声明在 `runtime` 之后＝
  必先于 runtime 析构，杜绝旧写法 `std::thread([&runtime]…).detach()` 在 `final→quit`
  之后仍引用可能已析构的 runtime。

实测判据（macOS 本机，钉 fenestra main `488eade6a58c7758c28ade5bdeaebb595b6f8a0e`，
构建直连共享主工作树（当时在途改动不含 WebView/消息通道路径，差异见文首复跑基线框），
验证层级＝真机真页面；`origin` 字段随本轮加入，故报告字节数与上一轮不可横比）：

| 场景 | 结果 |
| --- | --- |
| 金路 | `phases=4 rejected=0 timedOut=false`，exit **0**，报告 5154 字节（4 相位＋urlPolicy＋summary；`/download/` 含 9 行 `[data-manifest]`，四相位 `origin='app://localhost'`） |
| 注入非法消息（裸 JSON＋`fns-probe:9:` 乱序各一条，每相位 2 条） | `rejected=8`＝全部拒收（上一轮为 7＝第 4 阶段退出竞态丢 1 条，本轮全数入账）、`phases` 仍 4、报告字节与金路逐位相同（5154）、报告内 `INJECTED` 命中 0 次 → 守卫既不推进也不污染取证面 |
| 拔掉第 2 阶段回执＋`FNS_PROBE_TIMEOUT_MS=9000` | `phases=2 timedOut=true`，exit **2**，部分报告照常落盘 2740 字节 → 看门狗＋非零退出＋部分产物三件齐 |
| `--click-probe` 无点击（反向锚，`FNS_PROBE_TIMEOUT_MS=8000`） | exit **2**，`click-report.json`＝`{probeReady:true, clicked:false, conclusive:false, timedOut:true, rejected:0}`（165 字节），`click-probe.json` 正常给出注入坐标 → 旧版「不确定态回 0＝假绿」已收口 |

坐标口径：`click-probe.json` 的 `x/y/width/height` 来自 `getBoundingClientRect`，是 **CSS 像素**，
且 `dpr=2`；真鼠标点击须按 `dpr` 换算并叠加窗口/标题栏偏移，不能直接当物理坐标用。

Windows 面（`--click-probe` 真鼠标点击）与 x11 分支本轮未在真机复跑，结论不代替；
上表只覆盖 macOS 面的四条（含 click-probe 的反向锚，不含真点击）。

