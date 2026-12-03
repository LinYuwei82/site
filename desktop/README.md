# xiaotu.online 的 Fenestra 桌面外壳

把本仓库的真实静态站点原样嵌入 Fenestra，验证 `app://` 资源协议、CSP 白名单、
404 回退与外链导航拦截。站点源文件不做修改，外壳也不再包含任何 URL/HTML 改写。

验证基于 Fenestra `d2e442e`（`D:\projects\fenestra` 工作区干净），未改动框架仓库。
该提交修复了 404 回退导航被误判为失败、并补齐 `NewWindowRequested` 拦截。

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
2. **宿主主动导航不拦截**：`IsUserInitiated=false` 的 `load_url` 外部地址不会被转交
   系统浏览器，属于有意行为，但应用需要注意。
3. **子页相对路径**：从 `/xiaotu/` 页面请求 `assets/css/site.css` 会解析成
   `/xiaotu/assets/css/site.css` 而 404；站点全部使用根绝对路径，真实页面不受影响。
4. **懒加载图片**：产品截图带 `loading="lazy"`，滚动前 `naturalWidth=0`，属正常行为。
5. **无 zstd**：本机未找到 zstd，`fns embed` 输出 `0 zstd / 21 raw`，资源全部原样存储。

> **台账指针（非证据，仅指针）**：本分支的后续处理已登记进 fenestra 仓库 issue——
> [#14](https://github.com/LinYuwei82/fenestra/issues/14)（消息通道命名空间与代际守卫、
> selftest 看门狗、click-probe 计时线程退出竞争）与
> [#15](https://github.com/LinYuwei82/fenestra/issues/15)（真实站点端到端证据归属、
> 在当前 fenestra HEAD 重跑刷新基线、Mote 装载路线迁移决策）。
> 本 README 的验证基线仍是 fenestra `d2e442e`，#15 的重跑落地前，上述结论不随框架 main 前进自动成立。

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
CSP 违规、内联脚本是否执行、清单行状态、404 回退结果，以及末尾的 `urlPolicy` 分类表。

`--click-probe` 会在页面左上角注入一个 `target="_blank"` 外链探针，把坐标写入
`click-probe.json`；外部用真实鼠标点击后，把 `probeTarget`、`clicked`、
`secondNavigation`、`stayedOnApp` 与最终 URL 写入 `click-report.json`。
