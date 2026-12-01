# xiaotu.online 的 Fenestra 桌面外壳

把本仓库的真实静态站点原样嵌入 Fenestra，验证 `app://` 资源协议、CSP 白名单、
404 回退与外链导航拦截。站点源文件不做修改，外壳也不再包含任何 URL/HTML 改写。

验证基于 Fenestra `679a563`（`D:\projects\fenestra` 工作区干净），未改动框架仓库。

## 构建与运行

```powershell
$env:FENESTRA_ROOT = "D:\projects\fenestra"
cmake -S desktop -B desktop/build -G "Visual Studio 17 2022" -A x64
cmake --build desktop/build --config Release --target xiaotu_site

desktop\build\Release\xiaotu-site.exe            # 正常打开窗口
desktop\build\Release\xiaotu-site.exe --selftest # 自动采集并写出 selftest-report.json
desktop\build\Release\xiaotu-site.exe --click-probe # 等外部真实鼠标点击外链探针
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

需要注意：WebView2 对 HTTP 404 导航的 `NavigationCompleted.IsSuccess` 是 `false`。
页面已经渲染，但 `on_navigation_completed(false)` 会被调用；应用不能把它当致命错误，
否则会误判或回滚。本次 selftest 对这条做定向处理。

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

用真实鼠标点击页面里注入的同页外链探针（`--click-probe`）：点击事件到达
（`clicked=true`），WebView 没有留在外站，最终 `location.href` 仍是
`app://localhost/index.html`（`stayedOnApp=true`），说明导航被取消并转交系统浏览器。
被取消的导航仍会触发一次 `NavigationCompleted`，最终 URL 需要通过页面内重新读取确认。

平台层只拦截 `IsUserInitiated` 为真的导航；宿主自己调用 `load_url` 的外链不会拦截。

## 仍存在的问题

1. **404 导航被引擎标记为失败**：页面渲染正常，但 `NavigationCompleted` 的
   `IsSuccess=false`，应用侧需要特判，否则容易误报加载失败。
2. **更新清单缺 CORS**：CSP 白名单已放行，但 `dl.xiaotu.online` 不返回
   `Access-Control-Allow-Origin`，`app://` 页面的 `Origin` 是 `null`，CORS 请求必然失败；
   需要在 OSS/网关侧配置 CORS，框架和外壳都补不了。
3. **`target="_blank"` 未覆盖**：站点外链几乎都带 `target="_blank"`，而 Windows 后端
   只注册了 `NavigationStarting`，没有 `NewWindowRequested` 处理。这类链接可能走弹窗
   路径而不是系统浏览器，属于框架能力缺口（本次未做真实点击验证）。
4. **宿主主动导航不拦截**：`IsUserInitiated=false` 的 `load_url` 外部地址不会被转交
   系统浏览器，属于有意行为，但应用需要注意。
5. **子页相对路径**：从 `/xiaotu/` 页面请求 `assets/css/site.css` 会解析成
   `/xiaotu/assets/css/site.css` 而 404；站点全部使用根绝对路径，真实页面不受影响。
6. **懒加载图片**：产品截图带 `loading="lazy"`，滚动前 `naturalWidth=0`，属正常行为。
7. **无 zstd**：本机未找到 zstd，`fns embed` 输出 `0 zstd / 21 raw`，资源全部原样存储。

## 打包体积

| 项目 | 体积 |
| --- | --- |
| 参与打包的站点文件 | 21 个 / 623,716 字节 |
| 站点仓库原始文件 | 705,118 字节（含 LICENSE、README、tools/render_site.py，未打包） |
| 生成 `assets.gen.cpp` | 3,319,052 字节（十六进制字面量，仅构建期存在） |
| `xiaotu-site.exe` | 956,928 字节（资源约占 65%） |
| `WebView2Loader.dll` | 195,424 字节 |
| 发行目录合计 | 1,152,352 字节（1.10 MiB） |
| 发行 ZIP | 625,593 字节 |

## 自检输出

`--selftest` 依次加载首页、`/xiaotu/`、`/download/index.html`、`/no-such-page`，
把页面内采集的 JSON 写入运行目录下的 `selftest-report.json`：路径与 MIME、CSP 内容、
CSP 违规、内联脚本是否执行、清单行状态、404 回退结果，以及末尾的 `urlPolicy` 分类表。

`--click-probe` 会在页面左上角注入一个外链探针，把坐标写入 `click-probe.json`；
外部用真实鼠标点击后，把 `clicked`、`secondNavigation`、`stayedOnApp` 与最终 URL
写入 `click-report.json`。
